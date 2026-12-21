# AWS Variables
variable "aws_region" {
  description = "AWS region for deployment"
  default = "us-east-1"
}

variable "aws_access_key" {
  description = "AWS access key ID"
  type = "string"
}

variable "aws_secret_key" {
  description = "AWS secret access key"
  type = "string"
}

# Azure Variables
variable "azure_subscription_id" {
  description = "Azure subscription ID"
  type = "string"
}

variable "azure_tenant_id" {
  description = "Azure tenant ID"
  type = "string"
}

variable "azure_client_id" {
  description = "Azure client ID"
  type = "string"
}

variable "azure_client_secret" {
  description = "Azure client secret"
  type = "string"
}

# Observability Variables
variable "langfuse_public_key" {
  description = "Langfuse public key"
  type = "string"
}

variable "langfuse_secret_key" {
  description = "Langfuse secret key"
  type = "string"
}

# Infrastructure Variables
variable "environment" {
  description = "Deployment environment (dev/staging/prod)"
  type = "string"
  default = "dev"
}

# Data warehouse variables
variable "warehouse_type" {
  description = "Type of data warehouse (duckdb/postgres)"
  type = "string"
  default = "duckdb"
}