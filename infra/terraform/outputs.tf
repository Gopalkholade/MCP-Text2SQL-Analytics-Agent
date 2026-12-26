output "aws_ecs_cluster_name" {
  description = "AWS ECS Fargate cluster name"
  value       = var.enable_aws ? aws_ecs_cluster.main[0].name : null
}

output "aws_agent_alb_dns" {
  description = "Public DNS name of the agent Application Load Balancer"
  value       = var.enable_aws ? aws_lb.agent[0].dns_name : null
}

output "aws_langfuse_secret_arn" {
  description = "ARN of the AWS Secrets Manager secret storing Langfuse credentials"
  value       = var.enable_aws ? aws_secretsmanager_secret.langfuse[0].arn : null
}

output "azure_container_app_fqdn" {
  description = "FQDN of the Azure Container App agent service"
  value       = var.enable_azure ? azurerm_container_app.agent[0].ingress[0].fqdn : null
}

output "langfuse_host" {
  description = "Configured Langfuse observability dashboard URL"
  value       = var.langfuse_host
}

output "warehouse_type" {
  description = "Configured analytical warehouse backend"
  value       = var.warehouse_type
}
