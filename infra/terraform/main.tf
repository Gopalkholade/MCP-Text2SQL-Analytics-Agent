terraform {
  required_version = ">= 1.5.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
    azure = {
      source  = "hashicorp/azuread"
      version = "~> 2.0"
    }
  }
}

# Provider configuration
provider "aws" {
  region = var.aws_region
}

provider "azure" {
  features {}
}

# Outputs
output "mcp_server_endpoint" {
  description = "MCP server endpoint URL"
  value = "http://localhost:8000"
}

output "langfuse_public_key" {
  description = "Langfuse public key for observability"
  value = var.langfuse_public_key
}

output "langfuse_secret_key" {
  description = "Langfuse secret key for observability"
  value = var.langfuse_secret_key
}