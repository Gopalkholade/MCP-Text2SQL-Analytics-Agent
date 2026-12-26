"""FastMCP Analytics Server exposing schema, semantic metrics, and read-only SQL tools."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml
from fastmcp import FastMCP

from src.mcp_server.db import (
    DEFAULT_MAX_ROWS,
    DEFAULT_TIMEOUT_SECONDS,
    execute_query_with_limits,
    explain_query_plan,
    get_schema_metadata,
)
from src.mcp_server.security import validate_sql_safety

METRICS_PATH = Path("config/semantic_metrics.yaml")
CONFIG_PATH = Path("config/agent_config.yaml")

mcp = FastMCP("Analytics-Engine")


def _load_security_defaults() -> Dict[str, Any]:
    if CONFIG_PATH.exists():
        cfg = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")) or {}
        return cfg.get("security", {})
    return {}


def load_semantic_metrics(metrics_path: Path | str = METRICS_PATH) -> Dict[str, Any]:
    path = Path(metrics_path)
    if not path.exists():
        return {"version": "1.0", "metrics": []}
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {"version": "1.0", "metrics": []}


def _get_schema_payload(table_filter: Optional[List[str]] = None) -> str:
    return json.dumps(get_schema_metadata(table_filter=table_filter), indent=2)


def _get_metrics_payload() -> str:
    return json.dumps(load_semantic_metrics(), indent=2)


@mcp.resource("schema://tables")
def get_warehouse_schema_tables() -> str:
    """Dynamic schema discovery returning table metadata, FKs, and descriptions."""
    return _get_schema_payload()


@mcp.resource("schema://main")
def get_warehouse_schema() -> str:
    """Backwards-compatible alias for schema://tables."""
    return _get_schema_payload()


@mcp.resource("metrics://definitions")
def get_metric_definitions_resource() -> str:
    """Standardized business semantic layer definitions (MRR, ARR, churn, NRR, AOV)."""
    return _get_metrics_payload()


@mcp.resource("semantic://metrics")
def get_semantic_definitions() -> str:
    """Backwards-compatible alias for metrics://definitions."""
    return _get_metrics_payload()


@mcp.tool()
def get_database_schema(tables: Optional[List[str]] = None) -> str:
    """Return table schemas, column descriptions, and foreign keys with optional table filter."""
    return _get_schema_payload(table_filter=tables)


@mcp.tool()
def get_metric_definitions() -> str:
    """Return standardized business semantic metric definitions as JSON."""
    return _get_metrics_payload()


@mcp.tool()
def execute_read_only_sql(
    sql: str,
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
    max_rows: int = DEFAULT_MAX_ROWS,
) -> str:
    """Validate SQL AST and execute a single read-only query with timeout and row caps."""
    defaults = _load_security_defaults()
    dialect = str(defaults.get("dialect", "duckdb"))
    is_safe, error_msg = validate_sql_safety(sql, dialect=dialect)
    if not is_safe:
        return json.dumps({"status": "error", "error_type": "ast_block", "message": f"Security Violation: {error_msg}"})

    try:
        result = execute_query_with_limits(
            sql,
            timeout_seconds=timeout_seconds or int(defaults.get("query_timeout_seconds", DEFAULT_TIMEOUT_SECONDS)),
            max_rows=max_rows or int(defaults.get("max_rows", DEFAULT_MAX_ROWS)),
        )
        return json.dumps(result)
    except TimeoutError as exc:
        return json.dumps({"status": "error", "error_type": "timeout", "message": str(exc)})
    except Exception as exc:
        return json.dumps({"status": "error", "error_type": "execution_error", "message": str(exc)})


@mcp.tool()
def execute_safe_sql(
    sql: str,
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
    max_rows: int = DEFAULT_MAX_ROWS,
) -> str:
    """Alias for execute_read_only_sql matching PRD FR-1.3."""
    return execute_read_only_sql(sql=sql, timeout_seconds=timeout_seconds, max_rows=max_rows)


@mcp.tool()
def execute_sql_query(query: str) -> str:
    """Backwards-compatible tool returning a JSON array of records or error object."""
    raw = json.loads(execute_read_only_sql(sql=query))
    if raw.get("status") != "ok":
        return json.dumps(raw)
    columns = raw["columns"]
    records = [dict(zip(columns, row)) for row in raw["rows"]]
    return json.dumps(records)


@mcp.tool()
def explain_query(sql: str, analyze: bool = False) -> str:
    """Validate SQL AST and return its execution plan without mutating data."""
    defaults = _load_security_defaults()
    dialect = str(defaults.get("dialect", "duckdb"))
    is_safe, error_msg = validate_sql_safety(sql, dialect=dialect)
    if not is_safe:
        return json.dumps({"status": "error", "error_type": "ast_block", "message": f"Security Violation: {error_msg}"})

    try:
        return json.dumps(explain_query_plan(sql, analyze=analyze))
    except Exception as exc:
        return json.dumps({"status": "error", "error_type": "execution_error", "message": str(exc)})


def main() -> None:
    parser = argparse.ArgumentParser(description="MCP Text2SQL Analytics Server")
    parser.add_argument("--transport", default="stdio", choices=["stdio", "sse", "streamable-http"])
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    if args.transport == "stdio":
        mcp.run(transport="stdio")
    else:
        mcp.run(transport=args.transport, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
