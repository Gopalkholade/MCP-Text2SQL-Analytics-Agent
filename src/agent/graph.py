"""LangGraph cyclical Text2SQL agent with RAG schema linking, AST guardrails,
MCP tool execution, self-healing retries, query caching, and Langfuse tracing.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import yaml
from langgraph.graph import END, START, StateGraph

from src.agent.cache import SlidingQueryCache, query_cache
from src.agent.state import AgentState
from src.agent.visualizer import (
    format_insights,
    format_table_output,
    generate_chart_payload,
    infer_chart_type,
    summarize_results,
)
from src.mcp_server.security import extract_ast_metadata, validate_sql_safety
from src.mcp_server.server import (
    execute_read_only_sql,
    get_metric_definitions,
)
from src.observability import new_trace_id, record_trace_event, trace_node
from src.rag.indexer import retrieve_schema_for_query

CONFIG_PATH = Path("config/agent_config.yaml")
SQL_BLOCK_RE = re.compile(r"```(?:sql)?\s*(.*?)```", re.IGNORECASE | re.DOTALL)
THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.IGNORECASE | re.DOTALL)


def load_agent_config(config_path: Path = CONFIG_PATH) -> Dict[str, Any]:
    if config_path.exists():
        return yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    return {}


def _extract_sql_from_llm_output(raw: str) -> str:
    """Extract clean SQL from LLM output (stripping think tags and markdown fences)."""
    cleaned = THINK_BLOCK_RE.sub("", raw)
    match = SQL_BLOCK_RE.search(cleaned)
    text = match.group(1) if match else cleaned
    return text.strip().rstrip(";").strip()


def _prune_context(text: str, max_tokens: int = 3500) -> str:
    """Enforce approximate input token cap (<4,000 tokens per PRD Section 5)."""
    max_chars = max_tokens * 4
    if len(text) <= max_chars:
        return text
    return text[:max_chars] + "\n... [context truncated for token budget]"


def _build_prompt(
    user_query: str,
    table_context: str,
    metrics_context: str,
    error_history: List[str],
    dialect: str = "duckdb",
    previous_sql: Optional[str] = None,
) -> str:
    parts = [
        f"You are an expert {dialect.upper()} Text2SQL analytics engineer.",
        "Return ONLY a single read-only SQL SELECT/WITH/UNION statement.",
        "Do NOT include explanations, markdown prose, or mutating SQL statements.",
        "Use exact table and column names from the schema context below.",
        "Only select, filter, and group by columns that the user explicitly asks for (do not add extra unrequested dimensions).",
        "When using CTEs, make sure every column referenced in the outer query is included in the CTE's SELECT list.",
        "",
        "### Relevant Schema & Metrics Context",
        _prune_context(table_context, max_tokens=2500),
    ]
    if metrics_context:
        parts.extend(["", "### Canonical Metric Definitions", _prune_context(metrics_context, max_tokens=700)])
    if error_history:
        recent_errors = "\n".join(f"- {err}" for err in error_history[-3:])
        if previous_sql:
            parts.extend(["", "### Previous Failed SQL", f"```sql\n{previous_sql}\n```"])
        parts.extend(
            [
                "",
                "### Previous Errors (FIX ALL OF THESE — DO NOT REPEAT THE SAME SQL)",
                recent_errors,
            ]
        )
    parts.extend(["", f"### Question\n{user_query}", "", "### SQL"])
    return "\n".join(parts)


def _call_openai_compatible(
    prompt: str,
    *,
    base_url: str,
    api_key: str,
    model_id: str,
    temperature: float,
    max_tokens: int,
    timeout: float = 60.0,
) -> Tuple[str, str, Dict[str, int]]:
    """Call any OpenAI-compatible chat completions endpoint using httpx (no cloud SDK needed).

    Works with Ollama, LM Studio, Gemini (OpenAI-compat), Groq, OpenRouter, vLLM, and OpenAI.
    """
    import httpx

    url = f"{base_url.rstrip('/')}/chat/completions"
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    payload = {
        "model": model_id,
        "messages": [
            {"role": "system", "content": "You are a precise SQL generator. Return ONLY a single read-only SQL query."},
            {"role": "user", "content": prompt},
        ],
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    resp = httpx.post(url, headers=headers, json=payload, timeout=timeout)
    resp.raise_for_status()
    data = resp.json()
    content = str(data["choices"][0]["message"]["content"])
    usage = data.get("usage") or {}
    return content, model_id, {
        "input": int(usage.get("prompt_tokens", max(1, len(prompt) // 4))),
        "output": int(usage.get("completion_tokens", max(1, len(content) // 4))),
    }


def _call_llm(prompt: str, cfg: Dict[str, Any]) -> Tuple[str, str, Dict[str, int]]:
    """Invoke configured LLM provider (free/local first: Ollama, Gemini, Groq, OpenAI-compatible;
    plus optional OpenAI, AWS Bedrock, and Azure OpenAI).

    Returns ``(raw_output, model_id, token_usage)``.
    """
    agent_cfg = cfg.get("agent", {})
    model_cfg = agent_cfg.get("model", {})
    temperature = float(agent_cfg.get("temperature", 0.0))
    max_tokens = int(agent_cfg.get("max_tokens", 2048))
    provider = os.getenv("LLM_PROVIDER", str(agent_cfg.get("provider", "auto"))).lower()

    # 1. Generic OpenAI-compatible endpoint (LM Studio, vLLM, OpenRouter, custom proxy)
    if provider in ("openai_compat", "auto") and os.getenv("LLM_BASE_URL"):
        base_url = os.environ["LLM_BASE_URL"]
        api_key = os.getenv("LLM_API_KEY", "")
        model_id = os.getenv("LLM_MODEL", str(model_cfg.get("openai_model", "gpt-4o-mini")))
        return _call_openai_compatible(
            prompt, base_url=base_url, api_key=api_key, model_id=model_id,
            temperature=temperature, max_tokens=max_tokens,
        )

    # 2. Google Gemini API (free tier via Google AI Studio, OpenAI-compatible endpoint)
    if provider in ("gemini", "auto") and os.getenv("GEMINI_API_KEY"):
        model_id = os.getenv("GEMINI_MODEL", str(model_cfg.get("gemini_model", "gemini-2.5-flash")))
        return _call_openai_compatible(
            prompt,
            base_url="https://generativelanguage.googleapis.com/v1beta/openai",
            api_key=os.environ["GEMINI_API_KEY"],
            model_id=model_id,
            temperature=temperature,
            max_tokens=max_tokens,
        )

    # 3. Groq (fast free tier, OpenAI-compatible endpoint)
    if provider in ("groq", "auto") and os.getenv("GROQ_API_KEY"):
        model_id = os.getenv("GROQ_MODEL", str(model_cfg.get("groq_model", "llama-3.3-70b-versatile")))
        return _call_openai_compatible(
            prompt,
            base_url="https://api.groq.com/openai/v1",
            api_key=os.environ["GROQ_API_KEY"],
            model_id=model_id,
            temperature=temperature,
            max_tokens=max_tokens,
        )

    # 4. Ollama (100% free & local — no API key or cloud account needed)
    if provider == "ollama" or (provider == "auto" and (os.getenv("OLLAMA_HOST") or os.getenv("OLLAMA_MODEL"))):
        ollama_host = os.getenv("OLLAMA_HOST", "http://localhost:11434").rstrip("/")
        model_id = os.getenv("OLLAMA_MODEL", str(model_cfg.get("ollama_model", "qwen2.5-coder:7b")))
        return _call_openai_compatible(
            prompt,
            base_url=f"{ollama_host}/v1",
            api_key="ollama",
            model_id=model_id,
            temperature=temperature,
            max_tokens=max_tokens,
            timeout=120.0,
        )

    # 5. OpenAI
    if provider in ("openai", "auto") and os.getenv("OPENAI_API_KEY"):
        model_id = os.getenv("OPENAI_MODEL", str(model_cfg.get("openai_model", "gpt-4o-mini")))
        return _call_openai_compatible(
            prompt,
            base_url="https://api.openai.com/v1",
            api_key=os.environ["OPENAI_API_KEY"],
            model_id=model_id,
            temperature=temperature,
            max_tokens=max_tokens,
        )

    # 6. Optional: AWS Bedrock (Claude 3.5 Sonnet)
    if provider in ("bedrock", "auto") and os.getenv("AWS_REGION") and os.getenv("BEDROCK_ENABLED", "true").lower() == "true":
        if provider == "bedrock" or os.getenv("AWS_ACCESS_KEY_ID") or os.getenv("AWS_PROFILE"):
            try:
                from langchain_aws import ChatBedrock

                model_id = os.getenv("BEDROCK_MODEL_ID", str(model_cfg.get("primary", "anthropic.claude-3-5-sonnet-20240620-v1:0")))
                llm = ChatBedrock(model_id=model_id, region_name=os.getenv("AWS_REGION"), model_kwargs={"temperature": temperature, "max_tokens": max_tokens})
                resp = llm.invoke(prompt)
                usage = getattr(resp, "usage_metadata", None) or {}
                return str(resp.content), model_id, {
                    "input": int(usage.get("input_tokens", 0)),
                    "output": int(usage.get("output_tokens", 0)),
                }
            except ImportError:
                if provider == "bedrock":
                    raise

    # 7. Optional: Azure OpenAI (GPT-4o)
    if provider in ("azure_openai", "auto") and os.getenv("AZURE_OPENAI_ENDPOINT") and os.getenv("AZURE_OPENAI_API_KEY"):
        try:
            from langchain_openai import AzureChatOpenAI

            deployment = os.getenv("AZURE_OPENAI_DEPLOYMENT", str(model_cfg.get("azure_deployment", "gpt-4o")))
            llm = AzureChatOpenAI(
                azure_deployment=deployment,
                temperature=temperature,
                max_tokens=max_tokens,
            )
            resp = llm.invoke(prompt)
            usage = getattr(resp, "usage_metadata", None) or {}
            return str(resp.content), f"azure/{deployment}", {
                "input": int(usage.get("input_tokens", 0)),
                "output": int(usage.get("output_tokens", 0)),
            }
        except ImportError:
            if provider == "azure_openai":
                raise

    raise RuntimeError(
        "No LLM provider configured. You do NOT need AWS or Azure — set any of:\n"
        "  - OLLAMA_MODEL=qwen2.5-coder:7b (100% free & local via Ollama)\n"
        "  - GEMINI_API_KEY=... (free tier from Google AI Studio)\n"
        "  - GROQ_API_KEY=... (free tier from Groq)\n"
        "  - LLM_BASE_URL=... & LLM_MODEL=... (any OpenAI-compatible API / LM Studio / OpenRouter)\n"
        "  - OPENAI_API_KEY=... (OpenAI)"
    )


def _heuristic_fallback_sql(user_query: str) -> str:
    """Offline fallback SQL generator used only when no LLM credentials are present."""
    q = user_query.lower()
    if "order" in q and "status" in q and "count" in q:
        return "SELECT status, COUNT(*) AS order_count FROM orders GROUP BY status ORDER BY order_count DESC"
    if "average order value" in q or "aov" in q:
        return (
            "SELECT c.segment, SUM(o.total_amount) / NULLIF(COUNT(DISTINCT o.order_id), 0) AS avg_order_value "
            "FROM customers c JOIN orders o ON c.customer_id = o.customer_id "
            "WHERE o.status = 'COMPLETED' GROUP BY c.segment"
        )
    if "mrr" in q or "monthly recurring revenue" in q:
        return "SELECT SUM(mrr_amount) AS mrr FROM subscriptions WHERE status = 'ACTIVE'"
    if "arr" in q or "annual recurring revenue" in q:
        return "SELECT SUM(mrr_amount) * 12 AS arr FROM subscriptions WHERE status = 'ACTIVE'"
    if "churn" in q:
        return (
            "SELECT 100.0 * COUNT(CASE WHEN status = 'CANCELLED' THEN 1 END) / NULLIF(COUNT(*), 0) "
            "AS churn_rate_pct FROM subscriptions"
        )
    if "product" in q and "revenue" in q:
        return (
            "SELECT p.product_name, SUM(oi.quantity * oi.unit_price) AS product_revenue "
            "FROM products p JOIN order_items oi ON p.product_id = oi.product_id "
            "JOIN orders o ON oi.order_id = o.order_id WHERE o.status = 'COMPLETED' "
            "GROUP BY p.product_name ORDER BY product_revenue DESC"
        )
    if "not placed" in q or "without" in q and "order" in q:
        return (
            "SELECT c.customer_id, c.company_name FROM customers c "
            "LEFT JOIN orders o ON c.customer_id = o.customer_id WHERE o.order_id IS NULL"
        )
    if "customer" in q and "total" in q:
        return (
            "SELECT c.customer_id, c.company_name, COALESCE(SUM(o.total_amount), 0) AS total_spent "
            "FROM customers c LEFT JOIN orders o ON c.customer_id = o.customer_id "
            "GROUP BY c.customer_id, c.company_name ORDER BY total_spent DESC"
        )
    if "revenue" in q or "order" in q:
        return "SELECT SUM(total_amount) AS total_revenue FROM orders WHERE status = 'COMPLETED'"
    return "SELECT customer_id, company_name, segment, industry, country FROM customers LIMIT 10"


LLMCallable = Callable[[str], Tuple[str, str, Dict[str, int]]]


def build_app(
    *,
    llm_callable: Optional[LLMCallable] = None,
    cache: Optional[SlidingQueryCache] = None,
    allow_heuristic_fallback: bool = True,
) -> Any:
    """Build and compile the LangGraph analytics workflow."""
    cfg = load_agent_config()
    sec_cfg = cfg.get("security", {})
    rag_cfg = cfg.get("rag", {})
    chart_cfg = cfg.get("charting", {})
    env = str(cfg.get("environment", "development"))
    dialect = str(sec_cfg.get("dialect", "duckdb"))
    default_max_retries = int(sec_cfg.get("max_retries", 3))
    timeout_seconds = int(sec_cfg.get("query_timeout_seconds", 15))
    max_rows = int(sec_cfg.get("max_rows", 1000))
    retrieval_k = int(rag_cfg.get("retrieval_k", 5))
    chart_lib = str(chart_cfg.get("library", "vega-lite"))
    active_cache = cache if cache is not None else query_cache

    @trace_node("route_context")
    def route_context(state: AgentState) -> Dict[str, Any]:
        user_query = state.get("user_query") or state.get("question") or ""
        trace_id = state.get("trace_id") or new_trace_id()
        table_context = state.get("table_context") or retrieve_schema_for_query(user_query, k=retrieval_k)
        metrics_context = state.get("metrics_context") or get_metric_definitions()
        return {
            "trace_id": trace_id,
            "user_query": user_query,
            "table_context": table_context,
            "metrics_context": metrics_context,
            "error_history": list(state.get("error_history") or []),
            "retry_count": int(state.get("retry_count", 0)),
            "max_retries": int(state.get("max_retries", default_max_retries)),
            "cache_hit": False,
            "escalated": False,
        }

    @trace_node("generate_sql")
    def generate_sql(state: AgentState) -> Dict[str, Any]:
        start = time.perf_counter()
        user_query = state.get("user_query", "")
        prompt = _build_prompt(
            user_query=user_query,
            table_context=state.get("table_context", ""),
            metrics_context=state.get("metrics_context", ""),
            error_history=state.get("error_history", []),
            dialect=dialect,
            previous_sql=state.get("generated_sql"),
        )

        # Allow pre-supplied generated_sql on initial pass only (e.g., unit tests).
        if state.get("generated_sql") and not state.get("error_history") and int(state.get("retry_count", 0)) == 0:
            return {
                "generated_sql": _extract_sql_from_llm_output(str(state["generated_sql"])),
                "model_id": state.get("model_id", "pre_supplied"),
                "token_usage": state.get("token_usage", {}),
            }

        try:
            if llm_callable is not None:
                raw_sql, model_id, token_usage = llm_callable(prompt)
            else:
                raw_sql, model_id, token_usage = _call_llm(prompt, cfg)
        except RuntimeError:
            if not allow_heuristic_fallback:
                raise
            raw_sql = _heuristic_fallback_sql(user_query)
            model_id = "heuristic-offline-fallback"
            token_usage = {"input": max(1, len(prompt) // 4), "output": max(1, len(raw_sql) // 4)}

        cleaned_sql = _extract_sql_from_llm_output(raw_sql)
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        record_trace_event(
            state.get("trace_id", new_trace_id()),
            "generate_sql",
            environment=env,
            model_id=model_id,
            latency_ms=elapsed_ms,
            token_usage=token_usage,
            status="ok",
            input_data={"question": user_query},
            output_data={"sql": cleaned_sql},
        )
        return {
            "generated_sql": cleaned_sql,
            "model_id": model_id,
            "token_usage": token_usage,
        }

    @trace_node("validate_ast")
    def validate_ast(state: AgentState) -> Dict[str, Any]:
        sql = state.get("generated_sql") or ""
        is_safe, error_msg = validate_sql_safety(sql, dialect=dialect)
        if not is_safe:
            errors = list(state.get("error_history") or []) + [f"AST Validation Error: {error_msg}"]
            return {
                "ast_valid": False,
                "ast_error": error_msg,
                "sql_ast": None,
                "error_history": errors,
                "retry_count": int(state.get("retry_count", 0)) + 1,
            }
        meta = extract_ast_metadata(sql, dialect=dialect)
        return {
            "ast_valid": True,
            "ast_error": None,
            "sql_ast": meta,
        }

    @trace_node("execute_mcp_query")
    def execute_mcp_query(state: AgentState) -> Dict[str, Any]:
        sql = state.get("generated_sql") or ""
        cache_enabled = bool(cfg.get("cache", {}).get("enabled", True))
        if cache_enabled:
            cached = active_cache.get(sql)
            if cached is not None:
                return {
                    "query_results": cached,
                    "execution_ok": True,
                    "execution_error": None,
                    "cache_hit": True,
                }

        raw_response = execute_read_only_sql(
            sql=sql,
            timeout_seconds=timeout_seconds,
            max_rows=max_rows,
        )
        parsed = json.loads(raw_response)
        if parsed.get("status") != "ok":
            err = str(parsed.get("message", "Unknown execution error"))
            errors = list(state.get("error_history") or []) + [f"Execution Error: {err}"]
            return {
                "query_results": None,
                "execution_ok": False,
                "execution_error": err,
                "error_history": errors,
                "retry_count": int(state.get("retry_count", 0)) + 1,
                "cache_hit": False,
            }

        if cache_enabled:
            active_cache.set(sql, parsed)
        return {
            "query_results": parsed,
            "execution_ok": True,
            "execution_error": None,
            "cache_hit": False,
        }

    @trace_node("inject_error_context")
    def inject_error_context(state: AgentState) -> Dict[str, Any]:
        """Prepare retry state with accumulated AST/engine error feedback."""
        return {
            "error_history": list(state.get("error_history") or []),
            "retry_count": int(state.get("retry_count", 0)),
        }

    @trace_node("fallback_escalation")
    def fallback_escalation(state: AgentState) -> Dict[str, Any]:
        errors = state.get("error_history") or []
        detail = "\n".join(f"- {e}" for e in errors) if errors else "- Unknown failure."
        msg = (
            f"Unable to safely execute query after {state.get('retry_count', 0)} attempt(s).\n"
            f"Question: {state.get('user_query', '')}\n"
            f"Errors encountered:\n{detail}"
        )
        record_trace_event(
            state.get("trace_id", new_trace_id()),
            "fallback_escalation",
            environment=env,
            model_id=state.get("model_id", "unknown"),
            status="escalated",
            metadata={"errors": errors},
        )
        return {"final_response": msg, "escalated": True, "status": "escalated"}

    @trace_node("synthesize_insights")
    def synthesize_insights(state: AgentState) -> Dict[str, Any]:
        result = state.get("query_results") or {}
        columns = result.get("columns", [])
        rows = result.get("rows", [])
        user_query = state.get("user_query", "")
        generated_sql = state.get("generated_sql", "")

        summary = summarize_results(columns, rows)
        insights = format_insights(user_query, summary)
        chart_type = infer_chart_type(columns, rows)
        chart_spec = generate_chart_payload(
            chart_type=chart_type,
            title=user_query or "Query Results",
            data_config={"columns": columns, "rows": rows},
            library=chart_lib,
        )
        table_md = format_table_output(columns, rows)
        response = (
            f"{insights}\n\n"
            f"SQL:\n```sql\n{generated_sql}\n```\n\n"
            f"Results:\n{table_md}\n\n"
            f"Chart Specification ({chart_lib}):\n```json\n{json.dumps(chart_spec, indent=2)}\n```"
        )
        record_trace_event(
            state.get("trace_id", new_trace_id()),
            "synthesize_insights",
            environment=env,
            model_id=state.get("model_id", "unknown"),
            status="ok",
            token_usage=state.get("token_usage"),
            metadata={"row_count": len(rows), "cache_hit": bool(state.get("cache_hit", False))},
        )
        return {
            "chart_spec": chart_spec,
            "final_response": response,
            "status": "ok",
        }

    def route_after_ast(state: AgentState) -> str:
        if state.get("ast_valid"):
            return "execute_mcp_query"
        if int(state.get("retry_count", 0)) < int(state.get("max_retries", default_max_retries)):
            return "inject_error_context"
        return "fallback_escalation"

    def route_after_execution(state: AgentState) -> str:
        if state.get("execution_ok"):
            return "synthesize_insights"
        if int(state.get("retry_count", 0)) < int(state.get("max_retries", default_max_retries)):
            return "inject_error_context"
        return "fallback_escalation"

    workflow = StateGraph(AgentState)
    workflow.add_node("route_context", route_context)
    workflow.add_node("generate_sql", generate_sql)
    workflow.add_node("validate_ast", validate_ast)
    workflow.add_node("execute_mcp_query", execute_mcp_query)
    workflow.add_node("inject_error_context", inject_error_context)
    workflow.add_node("fallback_escalation", fallback_escalation)
    workflow.add_node("synthesize_insights", synthesize_insights)

    workflow.add_edge(START, "route_context")
    workflow.add_edge("route_context", "generate_sql")
    workflow.add_edge("generate_sql", "validate_ast")
    workflow.add_conditional_edges(
        "validate_ast",
        route_after_ast,
        {
            "execute_mcp_query": "execute_mcp_query",
            "inject_error_context": "inject_error_context",
            "fallback_escalation": "fallback_escalation",
        },
    )
    workflow.add_conditional_edges(
        "execute_mcp_query",
        route_after_execution,
        {
            "synthesize_insights": "synthesize_insights",
            "inject_error_context": "inject_error_context",
            "fallback_escalation": "fallback_escalation",
        },
    )
    workflow.add_edge("inject_error_context", "generate_sql")
    workflow.add_edge("synthesize_insights", END)
    workflow.add_edge("fallback_escalation", END)

    return workflow.compile()


app = build_app()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the MCP Text2SQL Analytics Agent")
    parser.add_argument("question", nargs="?", help="Natural language analytical question.")
    parser.add_argument("--json", action="store_true", help="Emit JSON output instead of formatted text.")
    args = parser.parse_args()

    question = args.question or input("Enter analytical question: ").strip()
    result = app.invoke({"user_query": question, "retry_count": 0})
    if args.json:
        print(
            json.dumps(
                {
                    "trace_id": result.get("trace_id"),
                    "status": result.get("status"),
                    "generated_sql": result.get("generated_sql"),
                    "chart_spec": result.get("chart_spec"),
                    "final_response": result.get("final_response"),
                },
                indent=2,
            )
        )
    else:
        print(result.get("final_response", ""))


if __name__ == "__main__":
    main()
