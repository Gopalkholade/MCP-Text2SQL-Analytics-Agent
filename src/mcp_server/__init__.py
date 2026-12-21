from src.mcp_server.server import mcp as mcp_app
from src.mcp_server.db import init_warehouse, get_read_only_connection
from src.mcp_server.security import validate_sql_safety