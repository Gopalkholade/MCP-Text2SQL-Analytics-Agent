"""Insight synthesis and declarative Vega-Lite / Plotly chart generation."""

from __future__ import annotations

from typing import Any, Dict, List, Sequence, Tuple


def _normalize_rows(
    columns: Sequence[str], rows: Sequence[Any]
) -> Tuple[List[str], List[List[Any]]]:
    """Accept either list-of-lists or list-of-dicts rows and normalize to list-of-lists."""
    cols = list(columns)
    norm_rows: List[List[Any]] = []
    for row in rows:
        if isinstance(row, dict):
            if not cols:
                cols = list(row.keys())
            norm_rows.append([row.get(c) for c in cols])
        elif isinstance(row, (list, tuple)):
            norm_rows.append(list(row))
        else:
            norm_rows.append([row])
    return cols, norm_rows


def _is_numeric(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_temporal_col(name: str) -> bool:
    lower = name.lower()
    return any(tok in lower for tok in ("date", "month", "year", "week", "quarter", "time", "day"))


def infer_chart_type(columns: Sequence[str], rows: Sequence[Any]) -> str:
    """Heuristically select the best visualization type for tabular results."""
    cols, norm_rows = _normalize_rows(columns, rows)
    if not cols or not norm_rows or len(norm_rows) == 1 and len(cols) == 1:
        return "table"

    numeric_cols = [
        i for i in range(len(cols)) if any(_is_numeric(r[i]) for r in norm_rows if i < len(r))
    ]
    non_numeric_cols = [i for i in range(len(cols)) if i not in numeric_cols]

    if len(numeric_cols) >= 2 and not non_numeric_cols:
        return "scatter"
    if numeric_cols and non_numeric_cols:
        first_dim = cols[non_numeric_cols[0]]
        if _is_temporal_col(first_dim):
            return "line"
        if len(norm_rows) <= 6 and any(k in cols[numeric_cols[0]].lower() for k in ("pct", "share", "rate", "ratio")):
            return "pie"
        if len(norm_rows) <= 30:
            return "bar"
    return "table"


def format_table_output(columns: Sequence[str], rows: Sequence[Any], max_rows: int = 20) -> str:
    """Format query results as a Markdown table."""
    cols, norm_rows = _normalize_rows(columns, rows)
    if not cols and not norm_rows:
        return "No data returned."

    lines: List[str] = []
    if cols:
        lines.append("| " + " | ".join(str(c) for c in cols) + " |")
        lines.append("| " + " | ".join(["---"] * len(cols)) + " |")

    for row in norm_rows[:max_rows]:
        formatted = ["NULL" if val is None else str(val) for val in row]
        lines.append("| " + " | ".join(formatted) + " |")

    if len(norm_rows) > max_rows:
        lines.append(f"\n_Showing first {max_rows} of {len(norm_rows)} rows._")
    return "\n".join(lines)


def summarize_results(columns: Sequence[str], rows: Sequence[Any]) -> Dict[str, Any]:
    """Compute concise statistical highlights from tabular query results."""
    cols, norm_rows = _normalize_rows(columns, rows)
    summary: Dict[str, Any] = {"row_count": len(norm_rows), "columns": cols}

    numeric_stats: Dict[str, Dict[str, float]] = {}
    for idx, col in enumerate(cols):
        nums = [float(r[idx]) for r in norm_rows if idx < len(r) and _is_numeric(r[idx])]
        if nums:
            numeric_stats[col] = {
                "min": round(min(nums), 2),
                "max": round(max(nums), 2),
                "sum": round(sum(nums), 2),
                "avg": round(sum(nums) / len(nums), 2),
            }
    if numeric_stats:
        summary["numeric_stats"] = numeric_stats
    return summary


def format_insights(question: str, results_summary: Dict[str, Any]) -> str:
    """Generate narrative takeaways from query results."""
    insights = [f"Query: {question}", f"- Returned {results_summary.get('row_count', 0)} row(s)."]
    cols = results_summary.get("columns", [])
    if cols:
        insights.append(f"- Columns: {', '.join(str(c) for c in cols)}")
    for col, stats in (results_summary.get("numeric_stats") or {}).items():
        insights.append(
            f"- {col}: sum={stats['sum']:,.2f}, avg={stats['avg']:,.2f}, "
            f"min={stats['min']:,.2f}, max={stats['max']:,.2f}"
        )
    return "\n".join(insights)


def generate_chart_payload(
    chart_type: str,
    title: str,
    data_config: Dict[str, Any],
    library: str = "vega-lite",
) -> Dict[str, Any]:
    """Generate a declarative Vega-Lite v5 or Plotly chart specification."""
    raw_cols = data_config.get("columns", [])
    raw_rows = data_config.get("rows", [])
    cols, norm_rows = _normalize_rows(raw_cols, raw_rows)
    records = [dict(zip(cols, r)) for r in norm_rows]

    effective_type = chart_type if chart_type != "auto" else infer_chart_type(cols, norm_rows)
    if effective_type == "table" or len(cols) < 2:
        return {
            "library": library,
            "chart_type": "table",
            "title": title,
            "columns": cols,
            "values": records[:50],
            "spec_version": "1.0",
        }

    x_field = cols[0]
    y_field = cols[1]
    numeric_cols = [c for i, c in enumerate(cols) if any(_is_numeric(r[i]) for r in norm_rows if i < len(r))]
    non_numeric_cols = [c for c in cols if c not in numeric_cols]
    if non_numeric_cols and numeric_cols:
        x_field = non_numeric_cols[0]
        y_field = numeric_cols[0]

    if library == "plotly":
        trace_type = "bar" if effective_type == "bar" else "scatter" if effective_type in ("line", "scatter") else "pie"
        trace: Dict[str, Any] = {"type": trace_type, "name": y_field}
        if trace_type == "pie":
            trace["labels"] = [rec.get(x_field) for rec in records]
            trace["values"] = [rec.get(y_field) for rec in records]
        else:
            trace["x"] = [rec.get(x_field) for rec in records]
            trace["y"] = [rec.get(y_field) for rec in records]
            if effective_type == "line":
                trace["mode"] = "lines+markers"
            elif effective_type == "scatter":
                trace["mode"] = "markers"
        return {
            "library": "plotly",
            "chart_type": effective_type,
            "data": [trace],
            "layout": {"title": title, "xaxis": {"title": x_field}, "yaxis": {"title": y_field}},
        }

    # Default: Vega-Lite v5 spec
    mark_map = {"bar": "bar", "line": {"type": "line", "point": True}, "scatter": "point", "pie": "arc"}
    x_type = "temporal" if _is_temporal_col(x_field) else "quantitative" if effective_type == "scatter" else "nominal"

    if effective_type == "pie":
        encoding: Dict[str, Any] = {
            "theta": {"field": y_field, "type": "quantitative"},
            "color": {"field": x_field, "type": "nominal"},
        }
    else:
        encoding = {
            "x": {"field": x_field, "type": x_type, "title": x_field},
            "y": {"field": y_field, "type": "quantitative", "title": y_field},
            "tooltip": [{"field": c} for c in cols[:5]],
        }

    return {
        "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
        "title": title,
        "data": {"values": records[:100]},
        "mark": mark_map.get(effective_type, "bar"),
        "encoding": encoding,
        "chart_type": effective_type,
        "library": "vega-lite",
    }
