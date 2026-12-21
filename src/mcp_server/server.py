from fastmcp import FastMCP
import json, yaml
from src.mcp_server.db import get_read_only_connection
from src.mcp_server.security import validate_sql_safety

mcp = FastMCP("Analytics-Engine")

@mcp.resource("schema://main")
def get_warehouse_schema() -> str:
    con = get_read_only_connection()
    tables = con.execute("SHOW TABLES").fetchall()
    schema_dump = []
    for (tbl,) in tables:
        ddl = con.execute(f"DESCRIBE {tbl}").fetchall()
        schema_dump.append({
            "table": tbl,
            "columns": [{"name": c[0], "type": c[1], "null": c[2]} for c in ddl]
        })
    return json.dumps(schema_dump, indent=2)

@mcp.resource("semantic://metrics")
def get_semantic_definitions() -> str:
    with open("config/semantic_metrics.yaml", "r") as f:
        return json.dumps(yaml.safe_load(f), indent=2)

@mcp.tool()
def execute_sql_query(query: str) -> str:
    is_safe, error_msg = validate_sql_safety(query)
    if not is_safe:
        return json.dumps({"status": "error", "message": f"Security Violation: {error_msg}"})
    try:
        con = get_read_only_connection()
        df = con.execute(query).fetchdf()
        return df.to_json(orient="records", date_format="iso")
    except Exception as e:
        return json.dumps({"status": "error", "message": str(e)})

if __name__ == "__main__":
    mcp.run()