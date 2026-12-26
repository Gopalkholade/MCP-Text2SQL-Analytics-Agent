<div align="center">

# MCP + Text2SQL Analytics Agent

**Autonomous, Read-Only Natural Language Analytics Powered by Model Context Protocol, LangGraph, RAG Schema-Linking & SQLGlot AST Security**

![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)
![FastMCP](https://img.shields.io/badge/Protocol-MCP-6C5CE7?style=for-the-badge)
![LangGraph](https://img.shields.io/badge/Orchestration-LangGraph-1C3C3C?style=for-the-badge)
![DuckDB](https://img.shields.io/badge/Warehouse-DuckDB%20%7C%20PostgreSQL-FFF000?style=for-the-badge&logo=duckdb&logoColor=black)
![SQLGlot](https://img.shields.io/badge/Security-SQLGlot%20AST-00B894?style=for-the-badge)
![Tests](https://img.shields.io/badge/pytest-29%20passed-2ECC71?style=for-the-badge&logo=pytest&logoColor=white)
![Ruff](https://img.shields.io/badge/ruff-clean-D7FF64?style=for-the-badge&logo=ruff&logoColor=black)
![Mypy](https://img.shields.io/badge/mypy-0%20issues-2A6DB2?style=for-the-badge)

*Ask analytical questions in plain English. Get validated, read-only SQL, real warehouse results, narrative insights, and declarative Vega-Lite / Plotly chart specs — locally with zero cloud account or deployed to AWS/Azure.*

[Architecture](#architecture) · [Quick Start](#quick-start-no-aws-or-azure-required) · [Live Demo Output](#live-example-output) · [Security](#defense-in-depth-sql-security) · [Benchmarks](#benchmarks--verification) · [Deployment](#deployment--cicd)

</div>

---

## Why This Project Stands Out

Enterprise Text2SQL fails in four predictable ways: **schema hallucination**, **unsafe DML/DDL execution**, **brittle runtime errors**, and **zero observability or evals**. This system addresses each one with production-grade engineering:

- **Decoupled MCP Tool Layer** — Separates agent reasoning from warehouse access via standard Model Context Protocol resources and tools (`stdio`, `sse`, `streamable-http`).
- **Defense-in-Depth Read-Only Safety** — Combines `sqlglot` AST allowlisting, forbidden-command blocking, read-only database connections, query timeouts, and row caps.
- **Self-Healing LangGraph Loop** — Traps AST and database binder/runtime errors, injects both the failed SQL and exact engine traceback back into the LLM, and retries up to 3 times before gracefully escalating.
- **Semantic Layer + RAG Schema-Linking** — Indexes table DDLs, column descriptions, foreign keys, sample values, and 9 canonical business metrics (`MRR`, `ARR`, `AOV`, churn, NRR, etc.) using Chroma + `all-MiniLM-L6-v2` (with a zero-dependency TF-IDF cosine fallback).
- **Provider-Agnostic & Local-First** — Works out of the box with **Ollama (100% free & local)**, **Gemini free tier**, **Groq free tier**, any **OpenAI-compatible API**, **OpenAI**, plus optional **AWS Bedrock** & **Azure OpenAI**.
- **Built-In Evaluation & Observability** — Includes a **52-query golden benchmark** (`EX` + AST table matching + failure taxonomy), 15-minute sliding TTL query caching, token-budget context pruning (`<4,000` tokens), and **Langfuse** tracing.

---

## Architecture

```mermaid
flowchart TD
    U["User Natural Language Question"] --> RC["route_context\n(RAG Schema-Linker + MCP Metrics)"]
    RC --> GEN["generate_sql\n(Ollama / Gemini / Groq / OpenAI / Bedrock / Azure)"]
    GEN --> AST["validate_ast\n(SQLGlot Security Gate)"]

    AST -->|Valid AST| EXEC["execute_mcp_query\n(Read-Only MCP Tool + 15m Cache)"]
    AST -->|Invalid AST & retries < 3| ERR["inject_error_context\n(Failed SQL + Engine Error)"]
    AST -->|retries >= 3| ESC["fallback_escalation\n(Structured Error Report)"]

    EXEC -->|Execution Error & retries < 3| ERR
    EXEC -->|retries >= 3| ESC
    ERR --> GEN

    EXEC -->|Rows + Columns| SYN["synthesize_insights\n(Summary + Markdown Table + Vega-Lite / Plotly)"]
    SYN --> OUT["Final Response + Langfuse Trace"]
    ESC --> OUT
```

### Warehouse Schema (Deterministic DuckDB Seed)
Five normalized relational tables seeded deterministically (`seed=42`) so benchmark results are reproducible across runs:

`customers` (100 rows) · `orders` (500 rows) · `subscriptions` (120 rows) · `products` (10 rows) · `order_items` (line items)

---

## Quick Start (No AWS or Azure Required)

### 1. Install
```bash
git clone <your-repo-url>
cd "MCP Text2SQL Analytics Agent"

# Using uv (recommended) or pip
uv venv .venv
uv pip install -e ".[dev]"

# Optional extras: [llm,rag,postgres,observability,api]
```

### 2. Initialize the Warehouse
```bash
python -m src.mcp_server.db init_warehouse --force
```

### 3. Pick Any Free / Local LLM Provider
Copy [`.env.example`](.env.example) to `.env` and configure **one** option:

| Provider | Cost | Setup |
| :--- | :--- | :--- |
| **Ollama (local)** | Free / Offline | `ollama pull qwen2.5-coder:7b` → set `OLLAMA_MODEL=qwen2.5-coder:7b` |
| **Google Gemini** | Free tier | Set `GEMINI_API_KEY=...` (defaults to `gemini-2.5-flash`) |
| **Groq** | Free tier | Set `GROQ_API_KEY=...` (defaults to `llama-3.3-70b-versatile`) |
| **OpenAI-Compatible** | Varies | Set `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL` (LM Studio, OpenRouter, vLLM) |
| **OpenAI / Bedrock / Azure** | Paid | Set `OPENAI_API_KEY`, `AWS_REGION`, or `AZURE_OPENAI_*` |

### 4. Run It!
```bash
# CLI agent
python -m src.agent.graph "Show active MRR by customer segment"

# Or JSON output (includes SQL, trace_id, and Vega-Lite chart spec)
python -m src.agent.graph "Show active MRR by customer segment" --json

# Start MCP Server (stdio for MCP clients, or SSE for network transport)
python -m src.mcp_server.server --transport stdio
python -m src.mcp_server.server --transport sse --port 8000

# Start FastAPI HTTP service
uvicorn src.agent.api:api --host 0.0.0.0 --port 8000
```

Or launch the **entire stack locally** with Docker Compose:
```bash
docker compose up --build
```

---

## Live Example Output

Real output captured locally against **Ollama (`qwen2.5:3b`)** running on DuckDB:

**Prompt:** `"Show active MRR by customer segment"`

```sql
WITH active_customers AS (
  SELECT customer_id
  FROM customers
  WHERE is_active = TRUE
),
active_subscriptions AS (
  SELECT subscription_id, customer_id, plan_name, mrr_amount, start_date
  FROM subscriptions
  WHERE status = 'ACTIVE'
  AND customer_id IN (SELECT customer_id FROM active_customers)
)
SELECT customers.segment, SUM(active_subscriptions.mrr_amount) AS active_mrr
FROM active_subscriptions
JOIN customers ON active_subscriptions.customer_id = customers.customer_id
GROUP BY customers.segment
```

| segment | active_mrr |
| :--- | ---: |
| Enterprise | 37,898.47 |
| Mid-Market | 21,469.40 |
| Startup | 43,488.36 |
| SMB | 25,473.62 |

- **Auto-generated summary:** `4 row(s)` · `sum=128,329.85` · `avg=32,082.46` · `min=21,469.40` · `max=43,488.36`
- **Auto-generated chart spec:** Declarative **Vega-Lite v5** bar chart (`mark: "bar"`, `x: segment`, `y: active_mrr`, interactive tooltips) — switchable to **Plotly** via `config/agent_config.yaml`.

---

## Defense-in-Depth SQL Security

Every generated query passes through **three independent layers** before returning data:

| Layer | Control | What It Blocks / Enforces |
| :--- | :--- | :--- |
| **1. Static AST Gate** (`sqlglot`) | Allowlist `SELECT`, `WITH`, `UNION`, `INTERSECT`, `EXCEPT` | Blocks `INSERT`, `UPDATE`, `DELETE`, `DROP`, `ALTER`, `CREATE`, `MERGE`, `TRUNCATE`, `GRANT`, `REVOKE`, CTE-wrapped mutations, stacked queries (`;`), and DuckDB system commands (`PRAGMA`, `ATTACH`, `COPY`, `SET`, `INSTALL`, `LOAD`) |
| **2. Read-Only Engine** | `duckdb.connect(..., read_only=True)` / PostgreSQL `default_transaction_read_only = on` | Prevents writes even at the database driver/role level ([`infra/postgres_readonly_role.sql`](infra/postgres_readonly_role.sql)) |
| **3. Resource Caps** | Hard timeout & fetch cap | Default **15s** query timeout, **1,000-row** cap (max 10,000), and `<4,000` input token context pruning |

---

## MCP Interface Contract

| Type | Name / URI | Description |
| :--- | :--- | :--- |
| Resource | `schema://tables` *(alias: `schema://main`)* | Dynamic JSON schema dump with tables, columns, descriptions & foreign keys |
| Resource | `metrics://definitions` *(alias: `semantic://metrics`)* | Standardized semantic layer definitions (MRR, ARR, AOV, churn, NRR, etc.) |
| Tool | `get_database_schema(tables?)` | Filtered schema metadata lookup |
| Tool | `get_metric_definitions()` | Canonical metric SQL formulas, filters & dimensions |
| Tool | `execute_read_only_sql(sql, timeout_seconds, max_rows)` *(alias: `execute_safe_sql`, `execute_sql_query`)* | AST-validated execution returning `columns`, `rows`, `row_count`, `truncated`, `execution_time_ms` |
| Tool | `explain_query(sql, analyze?)` | Safe execution plan inspection for query tuning |

---

## Benchmarks & Verification

Run all local checks:
```bash
ruff check src tests
mypy src
pytest tests/ -v
python tests/evaluate_execution_accuracy.py --mode ground-truth --threshold 100.0
python tests/evaluate_execution_accuracy.py --mode agent --limit 10 --no-fail
```

| Check | Result | Notes |
| :--- | :--- | :--- |
| **Unit, AST & Integration Tests** (`pytest`) | **29 / 29 passed** | Security, MCP tools, RAG, cache, visualizer, retry & escalation |
| **Lint** (`ruff check src tests`) | **0 issues** | Clean imports and formatting rules |
| **Type Check** (`mypy src`) | **0 issues** | 14 source files checked |
| **Golden Dataset Ground Truth** | **52 / 52 (100.00%)** | Filters, aggregations, metrics, joins, anti-joins, time buckets, CTEs, `HAVING`, window functions |
| **Live Ollama (`qwen2.5:3b`) 10-Case Spot Check** | **100% AST Table Match · 20% EX** | 0 AST blocks, 0 syntax errors; `3B` model differed on exact column projections/filters vs golden SQL — try `qwen3.5:9b`, Gemini, Groq, Claude 3.5 Sonnet, or GPT-4o for higher strict EX |

> `<think>...</think>` blocks emitted by reasoning models (e.g., Qwen3 / Qwen3.5) are automatically stripped before AST validation.

---

## Repository Structure

```text
├── .github/workflows/
│   ├── test-ci.yml                   # Ruff, mypy, pytest, Terraform validate & Checkov
│   └── eval-gate.yml                 # Ground-truth (100%) + live LLM EX (>=85%) gates
├── config/
│   ├── agent_config.yaml             # Provider, RAG, security, cache & chart config
│   └── semantic_metrics.yaml         # 9 canonical business metrics (MRR, ARR, AOV, churn, NRR...)
├── docker/
│   ├── Dockerfile.agent              # Multi-stage non-root FastAPI agent image
│   └── Dockerfile.mcp                # Multi-stage non-root FastMCP server image
├── infra/
│   ├── postgres_readonly_role.sql    # Least-privilege PostgreSQL read-only role DDL
│   └── terraform/                    # Optional AWS ECS Fargate + Bedrock & Azure ACA IaC
├── src/
│   ├── mcp_server/                   # db.py, security.py (sqlglot AST), server.py (FastMCP)
│   ├── agent/                        # state.py, graph.py (LangGraph), cache.py, visualizer.py, api.py
│   ├── rag/indexer.py                # Chroma + SentenceTransformers with TF-IDF fallback
│   └── observability.py              # Langfuse @observe wrapper + local fallback
├── tests/
│   ├── golden_dataset.json           # 52 curated NL-to-SQL benchmark queries
│   ├── evaluate_execution_accuracy.py # EX + AST structural eval harness (--limit supported)
│   ├── test_security_ast.py          # 21 AST guardrail, dialect & comparator tests
│   └── test_agent_and_mcp.py         # 8 warehouse, MCP, RAG, cache, chart & retry tests
├── .env.example                      # Zero-cloud & enterprise provider configuration template
├── docker-compose.yml                # Full local multi-container stack
└── pyproject.toml                    # Packaging, optional extras & tool configs
```

---

## Deployment & CI/CD

- **Local Containers**: [`docker-compose.yml`](docker-compose.yml) runs multi-stage non-root images ([`Dockerfile.mcp`](docker/Dockerfile.mcp) & [`Dockerfile.agent`](docker/Dockerfile.agent)) sharing a persistent DuckDB volume.
- **Enterprise Cloud (Optional)**: [`infra/terraform/`](infra/terraform/main.tf) provisions AWS ECS Fargate in private subnets + ALB + Secrets Manager + Bedrock IAM, with an optional Azure Container Apps stack (`enable_azure = true`).
- **GitHub Actions**: [`test-ci.yml`](.github/workflows/test-ci.yml) runs linting, typing, tests, Terraform validation, and Checkov; [`eval-gate.yml`](.github/workflows/eval-gate.yml) validates the 52-query ground truth (100% gate) and triggers live agent EX benchmarking whenever an LLM secret is configured.

---

<div align="center">

*Built as an end-to-end reference architecture for secure, observable, evaluation-driven AI data platforms.*

</div>
