# MCP + Text2SQL Analytics Agent

An enterprise-grade autonomous system that translates natural language questions into safe, performant SQL queries, executes them against analytical data stores, and returns structured insights with auto-generated visualizations.

Built on the Model Context Protocol (MCP) standard, the solution decouples agentic reasoning from data layer tools, guaranteeing strict isolation, deterministic schema access, and deterministic guardrails.

## Quick Start

```bash
# 1. Initialize the warehouse database
python -m src.mcp_server.db init_warehouse

# 2. Start the MCP server
python -m src.mcp_server.server

# 3. In another terminal, test the schema resource
curl -s http://localhost:8000/schema://main | python -m json.tool

# 4. Test semantic metrics
curl -s http://localhost:8000/semantic://metrics | python -m json.tool

# 5. Test SQL execution (safe, read-only)
curl -s -X POST http://localhost:8000/tools/execute_sql_query -d '{"query": "SELECT * FROM customers LIMIT 5"}'
```

## Architecture

The system follows a structured end-to-end flow:

1. **User Natural Language Ingestion** - Client sends an analytical question with session context
2. **LangGraph Orchestrator Initialization** - State is initialized with trace IDs and query context
3. **RAG Schema Linking** - User prompt is embedded and queried against vector-indexed catalog
4. **MCP Resource Fetch** - Exact schema and metric definitions are fetched from the MCP server
5. **LLM SQL Generation** - Prompt, schemas, and dialect rules are dispatched to generate SQL
6. **SQLGlot AST Security Gate** - SQL is parsed ensuring strictly read-only SELECT/WITH/UNION constructs
7. **MCP Safe Execution** - Validated SQL is executed against read-only replicas with timeout and row limits
8. **Error Self-Correction Loop** - Syntax or execution errors trigger up to 3 retry attempts
9. **Chart & Insight Synthesis** - Tabular output is formatted into narrative takeaways and declarative chart payload
10. **Langfuse Observability Trace** - Spans are flushed covering token usage, latency, and execution results

## Repository Structure

```
mcp-text2sql-agent/
├── .github/workflows/    # CI/CD pipelines
├── config/               # Semantic metrics and agent configuration
├── data/                 # Seeds and warehouse database
├── docker/               # Container definitions
├── infra/terraform       # Infrastructure as code
├── src/                  # Source code
│   ├── mcp_server/       # MCP server implementation
│   ├── agent/            # LangGraph orchestrator
│   └── rag/              # Retrieval-augmented generation indexer
├── tests/                # Evaluation suite and golden dataset
└── README.md
```

## Development Phases

- **Phase 1 (Weeks 1-2)**: Core Protocol & Tool Setup - MCP server for PostgreSQL & DuckDB
- **Phase 2 (Weeks 3-4)**: Agent & AST Governance - LangGraph flow with RAG and retry logic
- **Phase 3 (Weeks 5-6)**: Evaluation Framework - 50+ golden NL-to-SQL test cases in CI/CD
- **Phase 4 (Weeks 7-8)**: Infrastructure & Tracing - Terraform templates, Langfuse observability

## Security

- **Zero-Trust Read-Only Isolation**: Database connections use read-only service accounts
- **Static AST Enforcement**: Client-side sqlglot validation precedes all database calls (<50ms overhead)
- **Query Timeout**: Hard 15-second timeout with 1,000-row cap
- **Context Pruning**: Input tokens limited to <4,000 tokens

## Observability

- Native Langfuse instrumentation for RAG retrieval, prompt chains, AST validation, and MCP tool calls
- Trace export with environment, model ID, latency, token usage, and outcome status