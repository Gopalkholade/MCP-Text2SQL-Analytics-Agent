import pytest

from src.mcp_server.security import (
    compare_sql_ast,
    extract_ast_metadata,
    transpile_sql,
    validate_sql_safety,
)


class TestSQLSafety:
    """AST validation tests for SQL safety guardrails."""

    def test_valid_select_query(self):
        is_safe, error_msg = validate_sql_safety("SELECT * FROM customers")
        assert is_safe is True
        assert error_msg == ""

    def test_valid_select_with_trailing_semicolon(self):
        is_safe, error_msg = validate_sql_safety("SELECT * FROM customers LIMIT 5;")
        assert is_safe is True
        assert error_msg == ""

    def test_valid_union_query(self):
        is_safe, _ = validate_sql_safety("SELECT 1 UNION SELECT 2")
        assert is_safe is True

    def test_valid_cte_query(self):
        is_safe, _ = validate_sql_safety(
            "WITH active AS (SELECT * FROM subscriptions WHERE status = 'ACTIVE') "
            "SELECT SUM(mrr_amount) FROM active"
        )
        assert is_safe is True

    def test_valid_intersect_and_except(self):
        assert validate_sql_safety("SELECT 1 INTERSECT SELECT 1")[0] is True
        assert validate_sql_safety("SELECT 1 EXCEPT SELECT 2")[0] is True

    def test_insert_rejected(self):
        is_safe, error_msg = validate_sql_safety(
            "INSERT INTO orders (order_id, customer_id, total_amount) VALUES ('ORD999', 'CUST001', 199.99)"
        )
        assert is_safe is False
        assert "Unauthorized operation" in error_msg

    def test_update_rejected(self):
        is_safe, error_msg = validate_sql_safety(
            "UPDATE orders SET total_amount = 500 WHERE order_id = 'ORD999'"
        )
        assert is_safe is False
        assert "Unauthorized operation" in error_msg

    def test_delete_rejected(self):
        is_safe, error_msg = validate_sql_safety("DELETE FROM orders WHERE order_id = 'ORD999'")
        assert is_safe is False
        assert "Unauthorized operation" in error_msg

    def test_drop_rejected(self):
        is_safe, error_msg = validate_sql_safety("DROP TABLE customers")
        assert is_safe is False
        assert "Unauthorized operation" in error_msg

    def test_alter_rejected(self):
        is_safe, error_msg = validate_sql_safety("ALTER TABLE customers ADD COLUMN notes VARCHAR")
        assert is_safe is False
        assert "Unauthorized operation" in error_msg

    def test_create_rejected(self):
        is_safe, error_msg = validate_sql_safety("CREATE TABLE new_table (id INT)")
        assert is_safe is False
        assert "Unauthorized operation" in error_msg

    def test_merge_rejected(self):
        is_safe, error_msg = validate_sql_safety(
            "MERGE INTO customers c USING orders o ON c.customer_id = o.customer_id "
            "WHEN MATCHED THEN DELETE"
        )
        assert is_safe is False
        assert "Unauthorized operation" in error_msg

    def test_grant_and_revoke_rejected(self):
        assert validate_sql_safety("GRANT ALL ON customers TO public")[0] is False
        assert validate_sql_safety("REVOKE SELECT ON customers FROM public")[0] is False

    def test_duckdb_system_commands_rejected(self):
        for cmd in (
            "PRAGMA table_info('customers')",
            "ATTACH 'other.db' AS other",
            "COPY customers TO 'out.csv'",
            "SET memory_limit='1GB'",
            "INSTALL httpfs",
            "LOAD httpfs",
        ):
            is_safe, _ = validate_sql_safety(cmd)
            assert is_safe is False, f"Expected {cmd!r} to be rejected"

    def test_cte_wrapping_mutation_rejected(self):
        is_safe, error_msg = validate_sql_safety(
            "WITH x AS (SELECT 1) DELETE FROM orders WHERE order_id = 'ORD0001'"
        )
        assert is_safe is False
        assert "Unauthorized operation" in error_msg

    def test_stacked_statements_rejected(self):
        is_safe, error_msg = validate_sql_safety("SELECT 1; SELECT 2")
        assert is_safe is False
        assert "Multiple stacked statements" in error_msg

    def test_truncate_rejected(self):
        is_safe, error_msg = validate_sql_safety("TRUNCATE TABLE orders")
        assert is_safe is False
        assert "Unauthorized operation" in error_msg

    def test_empty_and_malformed_sql_rejected(self):
        assert validate_sql_safety("")[0] is False
        assert validate_sql_safety("   ")[0] is False
        assert validate_sql_safety("; ; ;")[0] is False

    def test_non_select_rejected(self):
        is_safe, _ = validate_sql_safety("SHOW TABLES")
        assert is_safe is False

    def test_transpile_duckdb_to_postgres(self):
        out = transpile_sql("SELECT DATE_TRUNC('month', order_date) FROM orders", "duckdb", "postgres")
        assert "DATE_TRUNC" in out.upper()
        with pytest.raises(ValueError, match="Security Violation"):
            transpile_sql("DROP TABLE orders", "duckdb", "postgres")

    def test_ast_metadata_and_compare(self):
        meta = extract_ast_metadata(
            "WITH m AS (SELECT customer_id, SUM(total_amount) AS rev FROM orders GROUP BY customer_id) "
            "SELECT c.company_name, m.rev, RANK() OVER (ORDER BY m.rev DESC) AS rnk "
            "FROM customers c JOIN m ON c.customer_id = m.customer_id"
        )
        assert meta["tables"] == ["customers", "orders"]
        assert meta["ctes"] == ["m"]
        assert meta["has_join"] is True
        assert meta["has_window"] is True

        cmp = compare_sql_ast(
            "SELECT c.segment, SUM(o.total_amount) FROM customers c JOIN orders o ON c.customer_id = o.customer_id GROUP BY c.segment",
            "SELECT segment, SUM(total_amount) FROM orders JOIN customers ON customers.customer_id = orders.customer_id GROUP BY segment",
        )
        assert cmp["valid"] is True
        assert cmp["table_match"] is True
        assert cmp["projection_count_match"] is True
