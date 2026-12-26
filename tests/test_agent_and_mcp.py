import json
from pathlib import Path

from src.agent.cache import SlidingQueryCache
from src.agent.graph import build_app
from src.agent.visualizer import (
    format_table_output,
    generate_chart_payload,
    infer_chart_type,
    summarize_results,
)
from src.mcp_server.db import get_schema_metadata, init_warehouse
from src.mcp_server.server import (
    execute_read_only_sql,
    execute_sql_query,
    explain_query,
    get_database_schema,
    get_metric_definitions,
)
from src.rag.indexer import SchemaIndexer
from tests.evaluate_execution_accuracy import load_golden_dataset, run_evaluation_suite


def test_warehouse_idempotent_and_schema(tmp_path: Path):
    db_file = tmp_path / "test_wh.duckdb"
    init_warehouse(db_file)
    # Re-running should be idempotent (no PK errors)
    init_warehouse(db_file)
    schema = get_schema_metadata(db_path=db_file)
    table_names = {t["table"] for t in schema}
    assert {"customers", "orders", "subscriptions", "products", "order_items"} <= table_names
    filtered = get_schema_metadata(table_filter=["orders"], db_path=db_file)
    assert [t["table"] for t in filtered] == ["orders"]
    assert len(filtered[0]["foreign_keys"]) == 1


def test_mcp_server_tools_and_guardrails():
    init_warehouse()
    schema = json.loads(get_database_schema(tables=["customers"]))
    assert len(schema) == 1 and schema[0]["table"] == "customers"

    metrics = json.loads(get_metric_definitions())
    metric_names = {m["name"] for m in metrics["metrics"]}
    assert {"monthly_recurring_revenue", "annual_recurring_revenue", "average_order_value"} <= metric_names

    ok = json.loads(execute_read_only_sql("SELECT status, COUNT(*) AS cnt FROM orders GROUP BY status", max_rows=2))
    assert ok["status"] == "ok"
    assert ok["row_count"] == 2
    assert ok["truncated"] is True

    compat = json.loads(execute_sql_query("SELECT customer_id FROM customers LIMIT 3"))
    assert isinstance(compat, list) and len(compat) == 3

    blocked = json.loads(execute_read_only_sql("DROP TABLE customers"))
    assert blocked["status"] == "error" and blocked["error_type"] == "ast_block"

    plan = json.loads(explain_query("SELECT * FROM customers LIMIT 5"))
    assert plan["status"] == "ok" and "plan" in plan


def test_rag_indexer_retrieval():
    init_warehouse()
    indexer = SchemaIndexer(vector_store="memory_tfidf")
    indexer.initialize()
    ctx = indexer.retrieve_schema_context("What is the monthly recurring revenue MRR by customer segment?", k=3)
    assert "subscriptions" in ctx.lower()
    assert "monthly_recurring_revenue" in ctx.lower()


def test_visualizer_and_table_formatting():
    cols = ["segment", "revenue"]
    rows_dicts = [{"segment": "Enterprise", "revenue": 12000.0}, {"segment": "SMB", "revenue": 4500.0}]
    table = format_table_output(cols, rows_dicts)
    assert "Enterprise" in table and "12000.0" in table

    assert infer_chart_type(["order_month", "revenue"], [["2024-01-01", 100.0], ["2024-02-01", 200.0]]) == "line"
    assert infer_chart_type(cols, rows_dicts) == "bar"

    vl = generate_chart_payload("bar", "Revenue by Segment", {"columns": cols, "rows": rows_dicts}, library="vega-lite")
    assert "$schema" in vl and vl["mark"] == "bar"

    pl = generate_chart_payload("bar", "Revenue by Segment", {"columns": cols, "rows": rows_dicts}, library="plotly")
    assert pl["library"] == "plotly" and pl["data"][0]["type"] == "bar"

    summary = summarize_results(cols, rows_dicts)
    assert summary["numeric_stats"]["revenue"]["sum"] == 16500.0


def test_sliding_query_cache():
    cache = SlidingQueryCache(ttl_seconds=60, max_entries=2)
    cache.set("SELECT 1", {"row_count": 1})
    assert cache.get("  select   1 ") == {"row_count": 1}
    cache.set("SELECT 2", {"row_count": 2})
    cache.set("SELECT 3", {"row_count": 3})
    assert cache.get("SELECT 1") is None  # evicted by LRU


def test_langgraph_self_correction_and_escalation():
    init_warehouse()
    attempts = {"count": 0}

    def flaky_llm(_prompt: str):
        attempts["count"] += 1
        if attempts["count"] == 1:
            return "DELETE FROM orders", "mock-llm", {"input": 10, "output": 5}
        if attempts["count"] == 2:
            return "SELECT nonexistent_col FROM customers", "mock-llm", {"input": 10, "output": 5}
        return "SELECT segment, COUNT(*) AS cnt FROM customers GROUP BY segment", "mock-llm", {"input": 10, "output": 12}

    test_app = build_app(llm_callable=flaky_llm, cache=SlidingQueryCache())
    result = test_app.invoke({"user_query": "Count customers by segment", "retry_count": 0})
    assert result["status"] == "ok"
    assert result["retry_count"] == 2
    assert attempts["count"] == 3
    assert result["chart_spec"]["chart_type"] == "bar"
    assert "Enterprise" in result["final_response"]

    # Always-unsafe LLM should hit fallback_escalation after 3 retries
    def unsafe_llm(_prompt: str):
        return "DROP TABLE customers", "mock-unsafe", {"input": 5, "output": 5}

    escalating_app = build_app(llm_callable=unsafe_llm, cache=SlidingQueryCache())
    esc_res = escalating_app.invoke({"user_query": "drop it", "retry_count": 0})
    assert esc_res["status"] == "escalated"
    assert esc_res["escalated"] is True
    assert esc_res["retry_count"] == 3


def test_golden_dataset_has_50_plus_valid_queries():
    cases = load_golden_dataset()
    assert len(cases) >= 50
    summary = run_evaluation_suite(mode="ground-truth", threshold=100.0)
    assert summary["execution_accuracy_pct"] == 100.0


def test_openai_compatible_provider_routing(monkeypatch):
    import httpx

    from src.agent.graph import _call_llm

    captured = {}

    class DummyResp:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "choices": [{"message": {"content": "SELECT COUNT(*) FROM customers"}}],
                "usage": {"prompt_tokens": 12, "completion_tokens": 6},
            }

    def fake_post(url, headers=None, json=None, timeout=None):
        captured["url"] = url
        captured["headers"] = headers
        captured["json"] = json
        return DummyResp()

    monkeypatch.setattr(httpx, "post", fake_post)
    for var in ("LLM_BASE_URL", "GEMINI_API_KEY", "GROQ_API_KEY", "OPENAI_API_KEY", "OLLAMA_HOST", "AWS_REGION", "AZURE_OPENAI_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("LLM_PROVIDER", "auto")
    monkeypatch.setenv("OLLAMA_MODEL", "qwen2.5-coder:7b")

    text, model_id, usage = _call_llm("Count customers", {"agent": {"provider": "auto"}})
    assert text == "SELECT COUNT(*) FROM customers"
    assert model_id == "qwen2.5-coder:7b"
    assert usage == {"input": 12, "output": 6}
    assert captured["url"] == "http://localhost:11434/v1/chat/completions"
