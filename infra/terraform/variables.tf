variable "project_name" {
  description = "Short project identifier used for naming resources"
  type        = string
  default     = "mcp-text2sql"
}

variable "environment" {
  description = "Deployment environment (dev/staging/prod)"
  type        = string
  default     = "dev"
}

variable "enable_aws" {
  description = "Provision AWS ECS Fargate + Bedrock IAM + ALB stack"
  type        = bool
  default     = true
}

variable "enable_azure" {
  description = "Provision Azure Container Apps stack"
  type        = bool
  default     = false
}

# AWS Variables
variable "aws_region" {
  description = "AWS region for deployment"
  type        = string
  default     = "us-east-1"
}

variable "vpc_cidr" {
  description = "CIDR block for the VPC"
  type        = string
  default     = "10.20.0.0/16"
}

variable "private_subnet_cidrs" {
  description = "Private subnet CIDRs for ECS tasks"
  type        = list(string)
  default     = ["10.20.1.0/24", "10.20.2.0/24"]
}

variable "public_subnet_cidrs" {
  description = "Public subnet CIDRs for ALB"
  type        = list(string)
  default     = ["10.20.101.0/24", "10.20.102.0/24"]
}

variable "availability_zones" {
  description = "Availability zones matching the subnet lists"
  type        = list(string)
  default     = ["us-east-1a", "us-east-1b"]
}

variable "bedrock_model_id" {
  description = "Amazon Bedrock model identifier"
  type        = string
  default     = "anthropic.claude-3-5-sonnet-20240620-v1:0"
}

variable "agent_image" {
  description = "Container image URI for the LangGraph agent API"
  type        = string
  default     = "ghcr.io/example/mcp-text2sql-agent:latest"
}

variable "task_cpu" {
  description = "ECS Fargate task CPU units"
  type        = string
  default     = "512"
}

variable "task_memory" {
  description = "ECS Fargate task memory (MiB)"
  type        = string
  default     = "1024"
}

variable "desired_count" {
  description = "Desired number of agent tasks"
  type        = number
  default     = 1
}

# Azure Variables
variable "azure_location" {
  description = "Azure region for Container Apps deployment"
  type        = string
  default     = "eastus"
}

# Observability Variables
variable "langfuse_public_key" {
  description = "Langfuse public key"
  type        = string
  sensitive   = true
  default     = ""
}

variable "langfuse_secret_key" {
  description = "Langfuse secret key"
  type        = string
  sensitive   = true
  default     = ""
}

variable "langfuse_host" {
  description = "Langfuse API host URL"
  type        = string
  default     = "https://cloud.langfuse.com"
}

# Warehouse Variables
variable "warehouse_type" {
  description = "Type of data warehouse (duckdb/postgres)"
  type        = string
  default     = "duckdb"
}
