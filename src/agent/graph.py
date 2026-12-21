from langgraph.graph import StateGraph, START, END
from typing import Dict, Any, Optional
from src.mcp_server.security import validate_sql_safety
from src.mcp_server.db import get_read_only_connection
from src.agent.visualizer import format_table_output, format_insights, generate_chart_payload

# Import nodes - these would be defined in a real implementation
# from src.mcp_server.server import get_warehouse_schema, execute_sql_query
# from src.rag.indexer import retrieve_schema_context

def route_context(state: Dict[str, Any]) -> str:
    """Route from START: retrieve schema and metric context."""
    user_query = state.get("user_query", "")
    # In a full implementation, this would call RAG to get schema context
    table_context = state.get("table_context", "")
    return "generate_sql"

def generate_sql(state: Dict[str, Any]) -> Dict[str, Any]:
    """Generate SQL from natural language using LLM."""
    # Placeholder: In production, this would call Bedrock/Azure OpenAI
    # with the schema context injected
    user_query = state.get("user_query", "")
    table_context = state.get("table_context", "")
    
    # Mock SQL generation for now
    generated_sql = f"-- Generated SQL for: {user_query}\nSELECT * FROM customers LIMIT 10;"
    
    # Validate AST safety
    is_safe, error_msg = validate_sql_safety(generated_sql)
    if not is_safe:
        return {
            "error_history": state.get("error_history", []) + [f"AST Validation: {error_msg}"],
            "retry_count": state.get("retry_count", 0) + 1,
        }
    
    return {
        "generated_sql": generated_sql,
        "sql_ast": "SELECT * FROM customers LIMIT 10",
    }

def validate_ast(state: Dict[str, Any]) -> Dict[str, Any]:
    """Validate the generated SQL AST."""
    generated_sql = state.get("generated_sql", "")
    if not generated_sql:
        return {"error_history": state.get("error_history", []) + ["No SQL generated"], "retry_count": state.get("retry_count", 0) + 1}
    
    is_safe, error_msg = validate_sql_safety(generated_sql)
    if not is_safe:
        return {
            "error_history": state.get("error_history", []) + [f"AST Validation: {error_msg}"],
            "retry_count": state.get("retry_count", 0) + 1,
        }
    
    return {"sql_ast": generated_sql}

def execute_mcp_query(state: Dict[str, Any]) -> Dict[str, Any]:
    """Execute the validated SQL via MCP server."""
    generated_sql = state.get("generated_sql", "")
    if not generated_sql:
        return {"error_history": state.get("error_history", []) + ["No SQL to execute"], "retry_count": state.get("retry_count", 0) + 1}
    
    try:
        con = get_read_only_connection()
        df = con.execute(generated_sql).fetchdf()
        rows = df.to_dict(orient="records")
        columns = df.columns.tolist()
        return {
            "query_results": [rows, columns],
            "retry_count": state.get("retry_count", 0),
        }
    except Exception as e:
        return {
            "error_history": state.get("error_history", []) + [f"Execution error: {str(e)}"],
            "retry_count": state.get("retry_count", 0) + 1,
        }

def synthesize_insights(state: Dict[str, Any]) -> Dict[str, Any]:
    """Synthesize chart and insights from query results."""
    query_results = state.get("query_results", [])
    generated_sql = state.get("generated_sql", "")
    user_query = state.get("user_query", "")
    
    if not query_results or len(query_results) < 2:
        return {"final_response": f"Query executed: {generated_sql}\nNo results returned."}
    
    rows, columns = query_results
    
    # Simple summary
    row_count = len(rows)
    summary = {
        "row_count": row_count,
        "columns": columns,
    }
    
    insights = format_insights(user_query, summary)
    chart_payload = generate_chart_payload(
        chart_type="table",
        title="Query Results",
        data_config={"columns": columns, "rows": rows[:5]}
    )
    
    response = f"""{insights}

Chart Specification: {json.dumps(chart_payload, indent=2)}

Raw Results:
{format_table_output(columns, rows)}"""
    
    return {"final_response": response}

# Build the LangGraph state machine
def build_app() -> StateGraph:
    """Build and return the LangGraph application."""
    workflow = StateGraph(AgentState)
    
    # Add nodes
    workflow.add_node("route_context", route_context)
    workflow.add_node("generate_sql", generate_sql)
    workflow.add_node("validate_ast", validate_ast)
    workflow.add_node("execute_mcp_query", execute_mcp_query)
    workflow.add_node("synthesize_insights", synthesize_insights)
    
    # Add edges
    workflow.add_edge(START, "route_context")
    workflow.add_edge("route_context", "generate_sql")
    workflow.add_edge("generate_sql", "validate_ast")
    
    # Conditional routing after AST validation
    def check_retry(state: Dict[str, Any]) -> str:
        retry_count = state.get("retry_count", 0)
        if retry_count >= 3:
            return "synthesize_insights"
        return "execute_mcp_query"
    
    workflow.add_conditional_edges(
        "validate_ast",
        check_retry,
        {
            "execute_mcp_query": "execute_mcp_query",
            "synthesize_insights": "synthesize_insights",
        }
    )
    
    workflow.add_edge("execute_mcp_query", "synthesize_insights")
    workflow.add_edge("synthesize_insights", END)
    
    return workflow.compile()


app = build_app()