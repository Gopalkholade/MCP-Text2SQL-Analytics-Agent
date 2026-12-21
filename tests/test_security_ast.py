import pytest
from src.mcp_server.security import validate_sql_safety


class TestSQLSafety:
    """AST validation tests for SQL safety guardrails."""

    def test_valid_select_query(self):
        """A simple SELECT query should pass validation."""
        is_safe, error_msg = validate_sql_safety("SELECT * FROM customers")
        assert is_safe is True
        assert error_msg == ""

    def test_valid_union_query(self):
        """A UNION query should pass validation."""
        is_safe, error_msg = validate_sql_safety("SELECT 1 UNION SELECT 2")
        assert is_safe is True

    def test_insert_rejected(self):
        """INSERT statements should be rejected."""
        is_safe, error_msg = validate_sql_safety("INSERT INTO orders (order_id, customer_id, total_amount) VALUES ('ORD999', 'CUST001', 199.99)")
        assert is_safe is False
        assert "Unauthorized operation" in error_msg

    def test_update_rejected(self):
        """UPDATE statements should be rejected."""
        is_safe, error_msg = validate_sql_safety("UPDATE orders SET total_amount = 500 WHERE order_id = 'ORD999'")
        assert is_safe is False
        assert "Unauthorized operation" in error_msg

    def test_delete_rejected(self):
        """DELETE statements should be rejected."""
        is_safe, error_msg = validate_sql_safety("DELETE FROM orders WHERE order_id = 'ORD999'")
        assert is_safe is False
        assert "Unauthorized operation" in error_msg

    def test_drop_rejected(self):
        """DROP statements should be rejected."""
        is_safe, error_msg = validate_sql_safety("DROP TABLE customers")
        assert is_safe is False
        assert "Unauthorized operation" in error_msg

    def test_create_rejected(self):
        """CREATE statements should be rejected."""
        is_safe, error_msg = validate_sql_safety("CREATE TABLE new_table (id INT)")
        assert is_safe is False
        assert "Unauthorized operation" in error_msg

    def test_stacked_statements_rejected(self):
        """Multiple stacked statements should be rejected."""
        is_safe, error_msg = validate_sql_safety("SELECT 1; SELECT 2")
        assert is_safe is False
        assert "Multiple stacked statements" in error_msg

    def test_truncate_rejected(self):
        """TRUNCATE statements should be rejected."""
        is_safe, error_msg = validate_sql_safety("TRUNCATE TABLE orders")
        assert is_safe is False
        assert "Unauthorized operation" in error_msg

    def test_malformed_sql_rejected(self):
        """SQL that can't be parsed should be rejected."""
        is_safe, error_msg = validate_sql_safety("; ; ;")
        assert is_safe is False
        assert "Syntax parsing failure" in error_msg

    def test_non_select_rejected(self):
        """Non-SELECT statements (e.g., SHOW) should be rejected."""
        is_safe, error_msg = validate_sql_safety("SHOW TABLES")
        assert is_safe is False
        assert "Statement must evaluate to a SELECT or UNION query" in error_msg