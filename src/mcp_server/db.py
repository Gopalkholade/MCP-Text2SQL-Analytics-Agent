"""Warehouse initialization, schema metadata, and safe read-only execution helpers.

Supports DuckDB (default, local analytical store) and PostgreSQL read-only replicas
configured via ``WAREHOUSE_TYPE=postgres`` and ``POSTGRES_READONLY_DSN``.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import random
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import duckdb

DB_PATH = Path(os.getenv("DUCKDB_PATH", "data/warehouse.duckdb"))
DEFAULT_TIMEOUT_SECONDS = 15
DEFAULT_MAX_ROWS = 1000
MAX_ALLOWED_ROWS = 10000

TABLE_METADATA: Dict[str, Dict[str, Any]] = {
    "customers": {
        "description": "B2B customer accounts across segments, industries, and regions.",
        "columns": {
            "customer_id": "Unique customer identifier (e.g., CUST001).",
            "company_name": "Registered company name.",
            "segment": "Customer tier: Enterprise, Mid-Market, SMB, or Startup.",
            "industry": "Industry vertical (SaaS, FinTech, Healthcare, Retail, Manufacturing, Energy).",
            "country": "Headquarters country code/name.",
            "is_active": "Whether the customer account is currently active.",
            "created_at": "Timestamp when the customer account was created.",
        },
        "foreign_keys": [],
    },
    "orders": {
        "description": "Transactional customer orders with lifecycle status and total value.",
        "columns": {
            "order_id": "Unique order identifier (e.g., ORD0001).",
            "customer_id": "Foreign key referencing customers.customer_id.",
            "order_date": "Calendar date when the order was placed.",
            "status": "Order status: COMPLETED, PENDING, or CANCELLED.",
            "total_amount": "Gross order value in USD.",
            "currency": "ISO 4217 currency code (USD).",
        },
        "foreign_keys": [
            {"column": "customer_id", "references_table": "customers", "references_column": "customer_id"}
        ],
    },
    "subscriptions": {
        "description": "Recurring SaaS subscription contracts used for MRR, ARR, churn, and NRR.",
        "columns": {
            "subscription_id": "Unique subscription identifier (e.g., SUB0001).",
            "customer_id": "Foreign key referencing customers.customer_id.",
            "plan_name": "Subscription tier: Starter, Growth, Pro, or Enterprise.",
            "mrr_amount": "Monthly recurring revenue in USD.",
            "status": "Contract status: ACTIVE, CANCELLED, or PAUSED.",
            "start_date": "Subscription start date.",
            "end_date": "Subscription end date (NULL if still active).",
        },
        "foreign_keys": [
            {"column": "customer_id", "references_table": "customers", "references_column": "customer_id"}
        ],
    },
    "products": {
        "description": "Product catalog with categories and standard list unit prices.",
        "columns": {
            "product_id": "Unique product identifier (e.g., PROD001).",
            "product_name": "Display name of the product.",
            "category": "Product category: Platform, Add-on, Analytics, or Support.",
            "unit_price": "Standard unit price in USD.",
        },
        "foreign_keys": [],
    },
    "order_items": {
        "description": "Line-item breakdown linking orders to specific products and quantities.",
        "columns": {
            "order_item_id": "Unique order line item identifier.",
            "order_id": "Foreign key referencing orders.order_id.",
            "product_id": "Foreign key referencing products.product_id.",
            "quantity": "Number of units ordered.",
            "unit_price": "Unit price billed at the time of order in USD.",
        },
        "foreign_keys": [
            {"column": "order_id", "references_table": "orders", "references_column": "order_id"},
            {"column": "product_id", "references_table": "products", "references_column": "product_id"},
        ],
    },
}

SCHEMA_DDL = """
CREATE TABLE IF NOT EXISTS customers (
    customer_id VARCHAR PRIMARY KEY,
    company_name VARCHAR NOT NULL,
    segment VARCHAR NOT NULL,
    industry VARCHAR NOT NULL,
    country VARCHAR NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS products (
    product_id VARCHAR PRIMARY KEY,
    product_name VARCHAR NOT NULL,
    category VARCHAR NOT NULL,
    unit_price DECIMAL(18, 2) NOT NULL
);

CREATE TABLE IF NOT EXISTS orders (
    order_id VARCHAR PRIMARY KEY,
    customer_id VARCHAR NOT NULL REFERENCES customers(customer_id),
    order_date DATE NOT NULL,
    status VARCHAR NOT NULL,
    total_amount DECIMAL(18, 2) NOT NULL,
    currency VARCHAR NOT NULL DEFAULT 'USD'
);

CREATE TABLE IF NOT EXISTS subscriptions (
    subscription_id VARCHAR PRIMARY KEY,
    customer_id VARCHAR NOT NULL REFERENCES customers(customer_id),
    plan_name VARCHAR NOT NULL,
    mrr_amount DECIMAL(18, 2) NOT NULL,
    status VARCHAR NOT NULL,
    start_date DATE NOT NULL,
    end_date DATE
);

CREATE TABLE IF NOT EXISTS order_items (
    order_item_id VARCHAR PRIMARY KEY,
    order_id VARCHAR NOT NULL REFERENCES orders(order_id),
    product_id VARCHAR NOT NULL REFERENCES products(product_id),
    quantity INTEGER NOT NULL,
    unit_price DECIMAL(18, 2) NOT NULL
);
"""


def _seed_data(con: duckdb.DuckDBPyConnection, seed: int = 42) -> None:
    """Populate warehouse tables deterministically if empty."""
    rng = random.Random(seed)
    base_date = date(2025, 1, 1)

    existing = con.execute("SELECT COUNT(*) FROM customers").fetchone()
    if existing and existing[0] > 0:
        return

    segments = ["Enterprise", "Mid-Market", "SMB", "Startup"]
    industries = ["SaaS", "FinTech", "Healthcare", "Retail", "Manufacturing", "Energy"]
    countries = ["USA", "UK", "Germany", "Canada", "India", "Australia"]

    customer_rows = []
    for i in range(1, 101):
        customer_id = f"CUST{i:03d}"
        created_at = datetime(2022, 1, 1) + timedelta(days=rng.randint(0, 1000))
        is_active = rng.random() > 0.12
        customer_rows.append(
            (
                customer_id,
                f"Company {customer_id}",
                rng.choice(segments),
                rng.choice(industries),
                rng.choice(countries),
                is_active,
                created_at,
            )
        )
    con.executemany("INSERT INTO customers VALUES (?, ?, ?, ?, ?, ?, ?)", customer_rows)

    products = [
        ("PROD001", "Core Analytics Platform", "Platform", 1200.00),
        ("PROD002", "Enterprise Data Hub", "Platform", 2500.00),
        ("PROD003", "Real-Time Telemetry Module", "Analytics", 800.00),
        ("PROD004", "Predictive Forecasting Pack", "Analytics", 950.00),
        ("PROD005", "SSO & Governance Add-on", "Add-on", 400.00),
        ("PROD006", "API Connector Suite", "Add-on", 350.00),
        ("PROD007", "Dedicated TAM Support", "Support", 1500.00),
        ("PROD008", "24x7 SLA Support", "Support", 750.00),
        ("PROD009", "Custom BI Dashboard Pack", "Analytics", 600.00),
        ("PROD010", "Audit Compliance Vault", "Add-on", 500.00),
    ]
    con.executemany("INSERT INTO products VALUES (?, ?, ?, ?)", products)

    statuses = ["COMPLETED", "COMPLETED", "COMPLETED", "PENDING", "CANCELLED"]
    order_rows = []
    item_rows = []
    item_idx = 1

    # Keep a few customers intentionally without orders for anti-join benchmark queries.
    ordering_customers = [f"CUST{i:03d}" for i in range(1, 93)]
    for i in range(1, 501):
        order_id = f"ORD{i:04d}"
        customer_id = rng.choice(ordering_customers)
        order_date = base_date - timedelta(days=rng.randint(0, 730))
        status = rng.choice(statuses)

        num_items = rng.randint(1, 3)
        chosen_products = rng.sample(products, k=num_items)
        order_total = 0.0
        for prod_id, _, _, unit_price in chosen_products:
            qty = rng.randint(1, 5)
            order_total += qty * unit_price
            item_rows.append((f"ITEM{item_idx:05d}", order_id, prod_id, qty, unit_price))
            item_idx += 1

        order_rows.append((order_id, customer_id, order_date, status, round(order_total, 2), "USD"))

    con.executemany("INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?)", order_rows)
    con.executemany("INSERT INTO order_items VALUES (?, ?, ?, ?, ?)", item_rows)

    plans = [
        ("Starter", 250.0),
        ("Growth", 750.0),
        ("Pro", 1800.0),
        ("Enterprise", 4500.0),
    ]
    sub_rows = []
    for i in range(1, 121):
        sub_id = f"SUB{i:04d}"
        customer_id = f"CUST{rng.randint(1, 100):03d}"
        plan_name, base_mrr = rng.choice(plans)
        mrr = round(base_mrr * rng.uniform(0.9, 1.3), 2)
        start_date = base_date - timedelta(days=rng.randint(30, 730))
        roll = rng.random()
        if roll < 0.72:
            status = "ACTIVE"
            end_date = None
        elif roll < 0.90:
            status = "CANCELLED"
            end_date = start_date + timedelta(days=rng.randint(30, 300))
        else:
            status = "PAUSED"
            end_date = None
        sub_rows.append((sub_id, customer_id, plan_name, mrr, status, start_date, end_date))

    con.executemany("INSERT INTO subscriptions VALUES (?, ?, ?, ?, ?, ?, ?)", sub_rows)


def init_warehouse(
    db_path: Optional[Path | str] = None,
    *,
    force: bool = False,
    seed: int = 42,
) -> Path:
    """Initialize and deterministically seed the DuckDB analytical warehouse."""
    target = Path(db_path) if db_path else DB_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    if force and target.exists():
        target.unlink()

    with duckdb.connect(str(target), read_only=False) as con:
        con.execute(SCHEMA_DDL)
        _seed_data(con, seed=seed)
    return target


def get_warehouse_type() -> str:
    return os.getenv("WAREHOUSE_TYPE", "duckdb").strip().lower()


def get_read_only_connection(db_path: Optional[Path | str] = None) -> Any:
    """Return a read-only database connection (DuckDB or PostgreSQL)."""
    if get_warehouse_type() == "postgres":
        try:
            import psycopg2
        except ImportError as exc:
            raise RuntimeError(
                "psycopg2 is required for PostgreSQL mode. Install with `pip install .[postgres]`."
            ) from exc

        dsn = os.getenv("POSTGRES_READONLY_DSN", "")
        if not dsn:
            raise RuntimeError("POSTGRES_READONLY_DSN environment variable is not set.")

        con = psycopg2.connect(dsn)
        con.set_session(readonly=True, autocommit=False)
        return con

    target = Path(db_path) if db_path else DB_PATH
    if not target.exists():
        init_warehouse(target)
    return duckdb.connect(str(target), read_only=True)


def get_schema_metadata(
    table_filter: Optional[List[str]] = None,
    db_path: Optional[Path | str] = None,
) -> List[Dict[str, Any]]:
    """Discover table metadata, columns, descriptions, and foreign keys."""
    allowed = {t.lower() for t in table_filter} if table_filter else None
    schema_dump: List[Dict[str, Any]] = []

    if get_warehouse_type() == "postgres":
        con = get_read_only_connection(db_path)
        try:
            with con.cursor() as cur:
                cur.execute(
                    """
                    SELECT table_name
                    FROM information_schema.tables
                    WHERE table_schema = 'public'
                    ORDER BY table_name
                    """
                )
                tables = [row[0] for row in cur.fetchall()]
                for tbl in tables:
                    if allowed and tbl.lower() not in allowed:
                        continue
                    cur.execute(
                        """
                        SELECT column_name, data_type, is_nullable
                        FROM information_schema.columns
                        WHERE table_schema = 'public' AND table_name = %s
                        ORDER BY ordinal_position
                        """,
                        (tbl,),
                    )
                    cols = cur.fetchall()
                    meta = TABLE_METADATA.get(tbl, {})
                    col_docs = meta.get("columns", {})
                    schema_dump.append(
                        {
                            "table": tbl,
                            "description": meta.get("description", ""),
                            "columns": [
                                {
                                    "name": c[0],
                                    "type": c[1],
                                    "null": c[2],
                                    "description": col_docs.get(c[0], ""),
                                }
                                for c in cols
                            ],
                            "foreign_keys": meta.get("foreign_keys", []),
                        }
                    )
        finally:
            con.close()
        return schema_dump

    with get_read_only_connection(db_path) as con:
        tables = [row[0] for row in con.execute("SHOW TABLES").fetchall()]
        for tbl in sorted(tables):
            if allowed and tbl.lower() not in allowed:
                continue
            ddl = con.execute(f'DESCRIBE "{tbl}"').fetchall()
            meta = TABLE_METADATA.get(tbl, {})
            col_docs = meta.get("columns", {})
            schema_dump.append(
                {
                    "table": tbl,
                    "description": meta.get("description", ""),
                    "columns": [
                        {
                            "name": c[0],
                            "type": c[1],
                            "null": c[2],
                            "description": col_docs.get(c[0], ""),
                        }
                        for c in ddl
                    ],
                    "foreign_keys": meta.get("foreign_keys", []),
                }
            )
    return schema_dump


def _serialize_value(val: Any) -> Any:
    if val is None or isinstance(val, (str, int, float, bool)):
        return val
    if isinstance(val, (datetime, date)):
        return val.isoformat()
    try:
        return float(val)
    except Exception:
        return str(val)


def _run_query_sync(
    sql: str,
    timeout_seconds: int,
    max_rows: int,
    db_path: Optional[Path | str] = None,
) -> Tuple[List[str], List[List[Any]], bool]:
    if get_warehouse_type() == "postgres":
        con = get_read_only_connection(db_path)
        try:
            with con.cursor() as cur:
                cur.execute(f"SET LOCAL statement_timeout = {int(timeout_seconds * 1000)}")
                cur.execute(sql)
                columns = [desc[0] for desc in (cur.description or [])]
                fetched = cur.fetchmany(max_rows + 1)
                truncated = len(fetched) > max_rows
                rows = [[_serialize_value(v) for v in row] for row in fetched[:max_rows]]
                return columns, rows, truncated
        finally:
            con.rollback()
            con.close()

    with get_read_only_connection(db_path) as con:
        rel = con.execute(sql)
        columns = [desc[0] for desc in (rel.description or [])]
        fetched = rel.fetchmany(max_rows + 1)
        truncated = len(fetched) > max_rows
        rows = [[_serialize_value(v) for v in row] for row in fetched[:max_rows]]
        return columns, rows, truncated


def execute_query_with_limits(
    sql: str,
    *,
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
    max_rows: int = DEFAULT_MAX_ROWS,
    db_path: Optional[Path | str] = None,
) -> Dict[str, Any]:
    """Execute a read-only query with timeout and row-limit guardrails."""
    effective_max_rows = max(1, min(int(max_rows), MAX_ALLOWED_ROWS))
    effective_timeout = max(1, int(timeout_seconds))
    start = time.perf_counter()

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(_run_query_sync, sql, effective_timeout, effective_max_rows, db_path)
        try:
            columns, rows, truncated = future.result(timeout=effective_timeout)
        except concurrent.futures.TimeoutError:
            elapsed_ms = (time.perf_counter() - start) * 1000.0
            raise TimeoutError(
                f"Query exceeded timeout limit of {effective_timeout}s ({elapsed_ms:.0f}ms)."
            )

    elapsed_ms = (time.perf_counter() - start) * 1000.0
    return {
        "status": "ok",
        "columns": columns,
        "rows": rows,
        "row_count": len(rows),
        "truncated": truncated,
        "execution_time_ms": round(elapsed_ms, 2),
    }


def explain_query_plan(
    sql: str,
    *,
    analyze: bool = False,
    db_path: Optional[Path | str] = None,
) -> Dict[str, Any]:
    """Return the database execution plan for a validated read-only SQL query."""
    explain_prefix = "EXPLAIN ANALYZE" if analyze else "EXPLAIN"
    with get_read_only_connection(db_path) as con:
        rows = con.execute(f"{explain_prefix} {sql}").fetchall()
    plan_lines = [" | ".join(str(part) for part in row) for row in rows]
    return {
        "status": "ok",
        "analyze": analyze,
        "plan": "\n".join(plan_lines),
        "estimated_steps": len(plan_lines),
    }


def export_seed_snapshot(output_dir: Path | str = "data/seeds") -> Path:
    """Export current table summaries to JSON under data/seeds."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    snapshot: Dict[str, int] = {}
    with get_read_only_connection() as con:
        for (tbl,) in con.execute("SHOW TABLES").fetchall():
            cnt = con.execute(f'SELECT COUNT(*) FROM "{tbl}"').fetchone()
            snapshot[tbl] = int(cnt[0]) if cnt else 0
    manifest = out / "manifest.json"
    manifest.write_text(json.dumps({"tables": snapshot}, indent=2), encoding="utf-8")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Warehouse database management CLI")
    parser.add_argument(
        "command",
        nargs="?",
        default="init_warehouse",
        choices=["init_warehouse", "export_manifest"],
    )
    parser.add_argument("--force", action="store_true", help="Recreate the database from scratch.")
    parser.add_argument("--db-path", default=None, help="Optional override path for DuckDB file.")
    args = parser.parse_args()

    if args.command == "init_warehouse":
        path = init_warehouse(args.db_path, force=args.force)
        print(f"Initialized warehouse at {path}")
    elif args.command == "export_manifest":
        path = export_seed_snapshot()
        print(f"Exported seed manifest to {path}")


if __name__ == "__main__":
    main()
