"""LangGraph state schema for the Text2SQL Analytics Agent."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, TypedDict


class AgentState(TypedDict, total=False):
    trace_id: str
    user_query: str
    question: str  # optional alias accepted on invoke
    table_context: str
    metrics_context: str
    generated_sql: Optional[str]
    sql_ast: Optional[Dict[str, Any]]
    ast_valid: bool
    ast_error: Optional[str]
    query_results: Optional[Dict[str, Any]]
    execution_ok: bool
    execution_error: Optional[str]
    error_history: List[str]
    retry_count: int
    max_retries: int
    chart_spec: Optional[Dict[str, Any]]
    final_response: str
    model_id: str
    token_usage: Dict[str, int]
    cache_hit: bool
    escalated: bool
    status: str
