import json, duckdb
from pandas.testing import assert_frame_equal
from src.agent.graph import app

def run_evaluation_suite(benchmark_path: str = "tests/golden_dataset.json"):
    with open(benchmark_path, "r") as f:
        cases = json.load(f)
    db = duckdb.connect("data/warehouse.duckdb", read_only=True)
    passed, total = 0, len(cases)

    for case in cases:
        gold_df = db.execute(case["ground_truth_sql"]).fetchdf()
        res = app.invoke({"question": case["prompt"], "retry_count": 0})
        try:
            # Extract generated SQL from the response
            generated_sql = res.get("generated_sql") or res.get("final_response", "")
            if generated_sql and "-- Generated SQL" in generated_sql:
                # Try to extract SQL from the mock response
                generated_sql = None
            if not generated_sql:
                continue
            pred_df = db.execute(generated_sql).fetchdf()
            assert_frame_equal(gold_df, pred_df, check_dtype=False, check_like=True)
            passed += 1
        except Exception as e:
            print(f"FAILED: {case['prompt']} - {e}")

    accuracy = (passed / total) * 100
    print(f"Final Accuracy: {accuracy:.2f}% ({passed}/{total})")
    assert accuracy >= 85.0, f"Accuracy {accuracy:.2f}% is below 85% threshold"