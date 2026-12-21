import sqlglot
from sqlglot import exp

MUTATION_EXPRESSIONS = (
    exp.Insert, exp.Update, exp.Delete, exp.Drop, exp.Alter,
    exp.Create, exp.Merge, exp.Command, exp.Truncate
)


def validate_sql_safety(query: str) -> tuple[bool, str]:
    try:
        parsed_expressions = sqlglot.parse(query, read="duckdb")
    except sqlglot.errors.ParseError as e:
        return False, f"Syntax parsing failure: {str(e)}"

    if not parsed_expressions or any(expr is None for expr in parsed_expressions):
        return False, "Empty or non-parsable statement."
    if len(parsed_expressions) > 1:
        return False, "Multiple stacked statements are forbidden."

    expression = parsed_expressions[0]
    for prohibited in MUTATION_EXPRESSIONS:
        if expression.find(prohibited):
            return False, f"Unauthorized operation: contains {prohibited.__name__} expression."

    if not isinstance(expression, (exp.Select, exp.Union)):
        return False, "Statement must evaluate to a SELECT or UNION query."
    return True, ""