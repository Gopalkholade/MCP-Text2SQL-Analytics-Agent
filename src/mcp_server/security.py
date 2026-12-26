"""SQL AST security validator, transpiler, and structural inspector using sqlglot."""

from __future__ import annotations

from typing import Any, Dict, List, Set, Tuple

import sqlglot
from sqlglot import exp

_MUTATION_NAMES = (
    "Insert",
    "Update",
    "Delete",
    "Drop",
    "Alter",
    "Create",
    "Merge",
    "Command",
    "Truncate",
    "TruncateTable",
    "Grant",
    "Revoke",
    "Set",
    "Copy",
    "Use",
    "Pragma",
    "Attach",
    "Detach",
    "LoadData",
    "Transaction",
    "Commit",
    "Rollback",
)

MUTATION_EXPRESSIONS: Tuple[type[exp.Expression], ...] = tuple(
    getattr(exp, name) for name in _MUTATION_NAMES if hasattr(exp, name)
)

_FORBIDDEN_LEADING_KEYWORDS = (
    "PRAGMA",
    "ATTACH",
    "DETACH",
    "INSTALL",
    "LOAD",
    "EXPORT",
    "IMPORT",
    "COPY",
    "CALL",
    "CHECKPOINT",
    "GRANT",
    "REVOKE",
    "TRUNCATE",
    "VACUUM",
    "SET",
)

ALLOWED_ROOT_EXPRESSIONS: Tuple[type[exp.Expression], ...] = tuple(
    expr for expr in (exp.Select, exp.Union, getattr(exp, "Intersect", None), getattr(exp, "Except", None)) if expr
)


def validate_sql_safety(query: str, dialect: str = "duckdb") -> tuple[bool, str]:
    """Validate that a SQL payload is a single, strictly read-only SELECT/WITH/set query.

    Returns ``(is_safe, error_message)``.
    """
    if not query or not query.strip():
        return False, "Empty or non-parsable statement."

    # Strip trailing semicolons only for single-statement tolerance; internal ';' still splits.
    cleaned = query.strip()
    upper_tokens = cleaned.lstrip("(").upper().split()
    if upper_tokens and upper_tokens[0] in _FORBIDDEN_LEADING_KEYWORDS:
        return False, f"Unauthorized operation: forbidden statement '{upper_tokens[0]}'."

    try:
        parsed_expressions = sqlglot.parse(cleaned, read=dialect)
    except sqlglot.errors.ParseError as exc:
        return False, f"Syntax parsing failure: {exc}"

    non_empty = [expr for expr in parsed_expressions if expr is not None]
    if not non_empty:
        return False, "Empty or non-parsable statement."
    if len(non_empty) > 1:
        return False, "Multiple stacked statements are forbidden."

    expression = non_empty[0]

    for prohibited in MUTATION_EXPRESSIONS:
        if expression.find(prohibited) is not None:
            return False, f"Unauthorized operation: contains {prohibited.__name__} expression."

    if not isinstance(expression, ALLOWED_ROOT_EXPRESSIONS):
        return False, "Statement must evaluate to a SELECT or UNION query."

    return True, ""


def transpile_sql(query: str, read_dialect: str = "duckdb", write_dialect: str = "postgres") -> str:
    """Transpile a validated SQL statement between supported dialects."""
    is_safe, error_msg = validate_sql_safety(query, dialect=read_dialect)
    if not is_safe:
        raise ValueError(f"Security Violation: {error_msg}")
    return sqlglot.transpile(query, read=read_dialect, write=write_dialect)[0]


def extract_ast_metadata(query: str, dialect: str = "duckdb") -> Dict[str, Any]:
    """Extract structural AST metadata (tables, projections, CTEs, clauses) for eval."""
    parsed = sqlglot.parse_one(query, read=dialect)
    ctes: Set[str] = {cte.alias_or_name.lower() for cte in parsed.find_all(exp.CTE) if cte.alias_or_name}
    tables: List[str] = sorted(
        {
            tbl.name.lower()
            for tbl in parsed.find_all(exp.Table)
            if tbl.name and tbl.name.lower() not in ctes
        }
    )
    projections: List[str] = []
    if isinstance(parsed, exp.Select):
        projections = [proj.alias_or_name.lower() or proj.sql(dialect=dialect).lower() for proj in parsed.expressions]

    return {
        "root_type": type(parsed).__name__,
        "tables": tables,
        "ctes": sorted(ctes),
        "projections": projections,
        "has_join": parsed.find(exp.Join) is not None,
        "has_group_by": parsed.find(exp.Group) is not None,
        "has_window": parsed.find(exp.Window) is not None,
    }


def compare_sql_ast(predicted_sql: str, golden_sql: str, dialect: str = "duckdb") -> Dict[str, Any]:
    """Compare structural AST overlap between predicted and golden SQL."""
    try:
        pred_meta = extract_ast_metadata(predicted_sql, dialect=dialect)
        gold_meta = extract_ast_metadata(golden_sql, dialect=dialect)
    except Exception as exc:
        return {"valid": False, "error": str(exc), "table_match": False, "projection_count_match": False}

    pred_tables = set(pred_meta["tables"])
    gold_tables = set(gold_meta["tables"])
    return {
        "valid": True,
        "table_match": pred_tables == gold_tables,
        "missing_tables": sorted(gold_tables - pred_tables),
        "extra_tables": sorted(pred_tables - gold_tables),
        "projection_count_match": len(pred_meta["projections"]) == len(gold_meta["projections"]),
        "predicted": pred_meta,
        "golden": gold_meta,
    }
