import json
from typing import Any, Dict, List, Optional


def format_table_output(columns: List[str], rows: List[List[Any]]) -> str:
    """Format query results as a markdown-like table string."""
    if not columns and not rows:
        return "No data returned."
    
    lines = []
    if columns:
        lines.append("| " + " | ".join(str(c) for c in columns) + " |")
        lines.append("| " + " | ".join(["---"] * len(columns)) + " |")
    
    for row in rows:
        formatted_row = []
        for val in row:
            if val is None:
                formatted_row.append("NULL")
            else:
                formatted_row.append(str(val))
        lines.append("| " + " | ".join(formatted_row) + " |")
    
    return "\n".join(lines)


def format_insights(question: str, results_summary: Dict[str, Any]) -> str:
    """Generate narrative takeaways from query results."""
    insights = [f"Query: {question}"]
    for key, value in results_summary.items():
        insights.append(f"- {key}: {value}")
    return "\n".join(insights)


def generate_chart_payload(
    chart_type: str,
    title: str,
    data_config: Dict[str, Any]
) -> Dict[str, Any]:
    """Generate a declarative chart specification (Plotly/Vega-Lite)."""
    return {
        "chart_type": chart_type,
        "title": title,
        "data": data_config,
        "spec_version": "1.0"
    }