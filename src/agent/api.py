"""Optional FastAPI HTTP entrypoint for containerized deployment of the agent."""

from __future__ import annotations

import json
from typing import Any, Dict

from fastapi import FastAPI
from pydantic import BaseModel

from src.agent.graph import app as agent_app
from src.mcp_server.server import get_database_schema, get_metric_definitions

api = FastAPI(title="MCP Text2SQL Analytics Agent", version="0.2.0")


class QueryRequest(BaseModel):
    question: str


@api.get("/health")
def health() -> Dict[str, str]:
    return {"status": "ok"}


@api.get("/schema")
def schema() -> Any:
    return json.loads(get_database_schema())


@api.get("/metrics")
def metrics() -> Any:
    return json.loads(get_metric_definitions())


@api.post("/query")
def run_query(req: QueryRequest) -> Dict[str, Any]:
    result = agent_app.invoke({"user_query": req.question, "retry_count": 0})
    return {
        "trace_id": result.get("trace_id"),
        "status": result.get("status"),
        "generated_sql": result.get("generated_sql"),
        "retry_count": result.get("retry_count", 0),
        "cache_hit": result.get("cache_hit", False),
        "query_results": result.get("query_results"),
        "chart_spec": result.get("chart_spec"),
        "final_response": result.get("final_response"),
    }
