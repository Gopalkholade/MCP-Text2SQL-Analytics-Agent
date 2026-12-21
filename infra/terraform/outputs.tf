# MCP Server Outputs
output "mcp_server_url" {
  description = "MCP server URL (STDIO/SSE)"
  value = "http://localhost:8000"
}

output "mcp_server_transport" {
  description = "MCP server transport mechanism"
  value = "stdio"
}

# Agent Outputs
output "langgraph_endpoint" {
  description = "LangGraph orchestrator endpoint"
  value = "http://localhost:8080"
}

# Observability Outputs
output "langfuse_url" {
  description = "Langfuse observability dashboard URL"
  value = "https://cloud.langfuse.com"
}

output "trace_id" {
  description = "Current trace ID for request correlation"
  value = ""
}

# Data Outputs
output "warehouse_path" {
  description = "Path to the warehouse database file"
  value = "data/warehouse.duckdb"
}

output "semantic_metrics_path" {
  description = "Path to the semantic metrics configuration"
  value = "config/semantic_metrics.yaml"
}