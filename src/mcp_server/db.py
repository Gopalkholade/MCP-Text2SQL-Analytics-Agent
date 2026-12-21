import duckdb
from pathlib import Path
import random
from datetime import datetime, timedelta

DB_PATH = Path("data/warehouse.duckdb")


def init_warehouse():
    """Initialize the warehouse database with schema and seed data."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(DB_PATH), read_only=False)
    con.execute("""
        CREATE TABLE IF NOT EXISTS customers (
            customer_id VARCHAR PRIMARY KEY,
            company_name VARCHAR NOT NULL,
            segment VARCHAR NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS orders (
            order_id VARCHAR PRIMARY KEY,
            customer_id VARCHAR REFERENCES customers(customer_id),
            order_date DATE NOT NULL,
            status VARCHAR NOT NULL,
            total_amount DECIMAL(18, 2) NOT NULL
        );
    """)

    # Seed customers
    segments = ["Enterprise", "SMB", "Mid-Market", "Startup"]
    for i in range(1, 101):
        customer_id = f"CUST{str(i).zfill(3)}"
        company_name = f"Company {customer_id}"
        segment = random.choice(segments)
        created_at = datetime.now() - timedelta(days=random.randint(0, 730))
        con.execute(
            "INSERT INTO customers VALUES (?, ?, ?, ?)",
            [customer_id, company_name, segment, created_at],
        )

    # Seed orders
    statuses = ["COMPLETED", "PENDING", "CANCELLED"]
    for i in range(1, 501):
        order_id = f"ORD{str(i).zfill(4)}"
        customer_id = f"CUST{str(random.randint(1, 100)).zfill(3)}"
        order_date = datetime.now() - timedelta(days=random.randint(0, 365))
        status = random.choice(statuses)
        total_amount = round(random.uniform(50.0, 5000.0), 2)
        con.execute(
            "INSERT INTO orders VALUES (?, ?, ?, ?, ?)",
            [order_id, customer_id, order_date.date(), status, total_amount],
        )

    con.close()


def get_read_only_connection():
    return duckdb.connect(str(DB_PATH), read_only=True)