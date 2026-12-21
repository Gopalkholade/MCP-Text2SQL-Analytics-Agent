from langgraph.graph import StateGraph, START, END
from typing import Dict, Any, List, Optional
from dataclasses import dataclass

@dataclass
class AgentState:
    user_query: str
    table_context: str
    generated_sql: Optional[str] = None
    sql_ast: Any = None
    query_results: Optional[List[Dict]] = None
    error_history: List[str] = None
    retry_count: int = 0
    final_response: str = ""

    def __post_init__(self):
        if self.error_history is None:
            self.error_history = []