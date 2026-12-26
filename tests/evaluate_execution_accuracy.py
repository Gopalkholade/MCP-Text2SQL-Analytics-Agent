"""Offline NL-to-SQL evaluation suite with AST comparison and failure taxonomy."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List

import pandas as pd
from pandas.testing import assert_frame_equal

from src.agent.graph import app as default_app
from src.mcp_server.db import DB_PATH, get_read_only_connection, init_warehouse
from src.mcp_server.security import compare_sql_ast, validate_sql_safety


def load_golden_dataset(benchmark_path: str | Path = "tests/golden_dataset.json") -> List[Dict[str, Any]]:
    raw = json.loads(Path(benchmark_path).read_text(encoding="utf-8"))
    if isinstance(raw, list):
        return raw
    if isinstance(raw, dict) and isinstance(raw.get("cases"), list):
        return raw["cases"]
    raise ValueError(f"Unsupported golden dataset format in {benchmark_path}")


def _normalize_df(df: pd.DataFrame) -> pd.DataFrame:
    normalized = df.copy()
    normalized.columns = [str(c).lower() for c in normalized.columns]
    if not normalized.empty:
        normalized = normalized.sort_values(by=list(normalized.columns)).reset_index(drop=True)
    return normalized


def _classify_failure(exc: Exception, ast_check: Dict[str, Any], is_safe: bool) -> str:
    msg = str(exc).lower()
    if not is_safe:
        return "AST_BLOCK"
    if "syntax" in msg or "parser" in msg:
        return "SYNTAX_ERROR"
    if "does not have a column" in msg or "referenced column" in msg or "not found" in msg:
        return "HALLUCINATED_COLUMN"
    if not ast_check.get("table_match", True):
        return "MISSING_JOIN"
    return "VALUE_MISMATCH"


def run_evaluation_suite(
    benchmark_path: str = "tests/golden_dataset.json",
    *,
    mode: str = "agent",
    threshold: float = 85.0,
    enforce_threshold: bool = True,
    agent_app: Any = None,
    limit: int | None = None,
) -> Dict[str, Any]:
    """Execute golden benchmark queries and report Execution Accuracy (EX) + AST metrics."""
    if not DB_PATH.exists():
        init_warehouse(DB_PATH)

    cases = load_golden_dataset(benchmark_path)
    if limit is not None and limit > 0:
        cases = cases[:limit]
    total = len(cases)
    if total == 0:
        raise ValueError("Golden dataset is empty.")

    active_app = agent_app if agent_app is not None else default_app
    passed = 0
    ast_table_matches = 0
    failures: Counter[str] = Counter()
    details: List[Dict[str, Any]] = []

    with get_read_only_connection(DB_PATH) as db:
        for idx, case in enumerate(cases, start=1):
            case_id = case.get("id", f"Q{idx:02d}")
            prompt = case["prompt"]
            gold_sql = case["ground_truth_sql"]
            gold_df = _normalize_df(db.execute(gold_sql).fetchdf())

            if mode == "ground-truth":
                pred_sql = gold_sql
            else:
                res = active_app.invoke({"user_query": prompt, "retry_count": 0})
                pred_sql = str(res.get("generated_sql") or "")

            is_safe, safety_err = validate_sql_safety(pred_sql)
            ast_check = compare_sql_ast(pred_sql, gold_sql) if pred_sql else {"table_match": False}
            if ast_check.get("table_match"):
                ast_table_matches += 1

            if not is_safe:
                failures["AST_BLOCK"] += 1
                details.append({"id": case_id, "status": "fail", "reason": "AST_BLOCK", "error": safety_err})
                continue

            try:
                pred_df = _normalize_df(db.execute(pred_sql).fetchdf())
                assert_frame_equal(
                    gold_df,
                    pred_df,
                    check_dtype=False,
                    check_names=False,
                    check_exact=False,
                    rtol=1e-3,
                    atol=1e-2,
                )
                passed += 1
                details.append({"id": case_id, "status": "pass"})
            except Exception as exc:
                category = _classify_failure(exc, ast_check, is_safe)
                failures[category] += 1
                details.append({"id": case_id, "status": "fail", "reason": category, "error": str(exc)[:200]})

    accuracy = (passed / total) * 100.0
    ast_accuracy = (ast_table_matches / total) * 100.0
    summary = {
        "mode": mode,
        "total": total,
        "passed": passed,
        "execution_accuracy_pct": round(accuracy, 2),
        "ast_table_match_pct": round(ast_accuracy, 2),
        "failure_breakdown": dict(failures),
        "details": details,
    }
    print(
        f"[{mode}] Execution Accuracy: {accuracy:.2f}% ({passed}/{total}) | "
        f"AST Table Match: {ast_accuracy:.2f}% | Failures: {dict(failures)}"
    )
    if enforce_threshold:
        assert accuracy >= threshold, f"Accuracy {accuracy:.2f}% is below {threshold:.2f}% threshold"
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Offline Text2SQL Evaluation Harness")
    parser.add_argument("--dataset", default="tests/golden_dataset.json")
    parser.add_argument("--mode", default="agent", choices=["agent", "ground-truth"])
    parser.add_argument("--threshold", type=float, default=85.0)
    parser.add_argument("--limit", type=int, default=None, help="Optional max number of cases to evaluate.")
    parser.add_argument("--no-fail", action="store_true", help="Report metrics without failing threshold.")
    args = parser.parse_args()

    run_evaluation_suite(
        benchmark_path=args.dataset,
        mode=args.mode,
        threshold=args.threshold,
        enforce_threshold=not args.no_fail,
        limit=args.limit,
    )


if __name__ == "__main__":
    main()
