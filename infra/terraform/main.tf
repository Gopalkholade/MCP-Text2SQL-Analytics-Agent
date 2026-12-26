terraform {
  required_version = ">= 1.5.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 4.0"
    }
  }
}

provider "aws" {
  region = var.aws_region
}

provider "azurerm" {
  features {}
  skip_provider_registration = true
}

locals {
  name_prefix = "${var.project_name}-${var.environment}"
  common_tags = {
    Project     = var.project_name
    Environment = var.environment
    ManagedBy   = "terraform"
  }
}

# =============================================================================
# AWS Stack: ECS Fargate (private subnets) + ALB + Secrets Manager + Bedrock IAM
# =============================================================================

resource "aws_vpc" "main" {
  count                = var.enable_aws ? 1 : 0
  cidr_block           = var.vpc_cidr
  enable_dns_hostnames = true
  enable_dns_support   = true
  tags                 = merge(local.common_tags, { Name = "${local.name_prefix}-vpc" })
}

resource "aws_subnet" "private" {
  count             = var.enable_aws ? length(var.private_subnet_cidrs) : 0
  vpc_id            = aws_vpc.main[0].id
  cidr_block        = var.private_subnet_cidrs[count.index]
  availability_zone = var.availability_zones[count.index]
  tags              = merge(local.common_tags, { Name = "${local.name_prefix}-private-${count.index}" })
}

resource "aws_subnet" "public" {
  count                   = var.enable_aws ? length(var.public_subnet_cidrs) : 0
  vpc_id                  = aws_vpc.main[0].id
  cidr_block              = var.public_subnet_cidrs[count.index]
  availability_zone       = var.availability_zones[count.index]
  map_public_ip_on_launch = true
  tags                    = merge(local.common_tags, { Name = "${local.name_prefix}-public-${count.index}" })
}

resource "aws_internet_gateway" "gw" {
  count  = var.enable_aws ? 1 : 0
  vpc_id = aws_vpc.main[0].id
  tags   = local.common_tags
}

resource "aws_cloudwatch_log_group" "agent" {
  count             = var.enable_aws ? 1 : 0
  name              = "/ecs/${local.name_prefix}-agent"
  retention_in_days = 30
  tags              = local.common_tags
}

resource "aws_cloudwatch_log_group" "mcp" {
  count             = var.enable_aws ? 1 : 0
  name              = "/ecs/${local.name_prefix}-mcp"
  retention_in_days = 30
  tags              = local.common_tags
}

resource "aws_secretsmanager_secret" "langfuse" {
  count = var.enable_aws ? 1 : 0
  name  = "${local.name_prefix}/langfuse"
  tags  = local.common_tags
}

resource "aws_secretsmanager_secret_version" "langfuse" {
  count     = var.enable_aws ? 1 : 0
  secret_id = aws_secretsmanager_secret.langfuse[0].id
  secret_string = jsonencode({
    LANGFUSE_PUBLIC_KEY = var.langfuse_public_key
    LANGFUSE_SECRET_KEY = var.langfuse_secret_key
    LANGFUSE_HOST       = var.langfuse_host
  })
}

resource "aws_ecs_cluster" "main" {
  count = var.enable_aws ? 1 : 0
  name  = "${local.name_prefix}-cluster"
  setting {
    name  = "containerInsights"
    value = "enabled"
  }
  tags = local.common_tags
}

data "aws_iam_policy_document" "ecs_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ecs-tasks.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "ecs_execution" {
  count              = var.enable_aws ? 1 : 0
  name               = "${local.name_prefix}-ecs-exec"
  assume_role_policy = data.aws_iam_policy_document.ecs_assume.json
  tags               = local.common_tags
}

resource "aws_iam_role_policy_attachment" "ecs_execution" {
  count      = var.enable_aws ? 1 : 0
  role       = aws_iam_role.ecs_execution[0].name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy"
}

resource "aws_iam_role" "ecs_task" {
  count              = var.enable_aws ? 1 : 0
  name               = "${local.name_prefix}-ecs-task"
  assume_role_policy = data.aws_iam_policy_document.ecs_assume.json
  tags               = local.common_tags
}

resource "aws_iam_role_policy" "bedrock_invoke" {
  count = var.enable_aws ? 1 : 0
  name  = "${local.name_prefix}-bedrock-invoke"
  role  = aws_iam_role.ecs_task[0].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"]
        Resource = "arn:aws:bedrock:${var.aws_region}::foundation-model/${var.bedrock_model_id}"
      },
      {
        Effect   = "Allow"
        Action   = ["secretsmanager:GetSecretValue"]
        Resource = aws_secretsmanager_secret.langfuse[0].arn
      }
    ]
  })
}

resource "aws_security_group" "alb" {
  count       = var.enable_aws ? 1 : 0
  name        = "${local.name_prefix}-alb-sg"
  description = "Allow HTTPS/HTTP ingress to ALB"
  vpc_id      = aws_vpc.main[0].id
  ingress {
    from_port   = 80
    to_port     = 80
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }
  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
  tags = local.common_tags
}

resource "aws_security_group" "tasks" {
  count       = var.enable_aws ? 1 : 0
  name        = "${local.name_prefix}-tasks-sg"
  description = "Allow ALB to reach agent container on port 8000"
  vpc_id      = aws_vpc.main[0].id
  ingress {
    from_port       = 8000
    to_port         = 8000
    protocol        = "tcp"
    security_groups = [aws_security_group.alb[0].id]
  }
  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
  tags = local.common_tags
}

resource "aws_lb" "agent" {
  count              = var.enable_aws ? 1 : 0
  name               = "${local.name_prefix}-alb"
  load_balancer_type = "application"
  subnets            = aws_subnet.public[*].id
  security_groups    = [aws_security_group.alb[0].id]
  tags               = local.common_tags
}

resource "aws_lb_target_group" "agent" {
  count       = var.enable_aws ? 1 : 0
  name        = "${local.name_prefix}-agent-tg"
  port        = 8000
  protocol    = "HTTP"
  target_type = "ip"
  vpc_id      = aws_vpc.main[0].id
  health_check {
    path                = "/health"
    healthy_threshold   = 2
    unhealthy_threshold = 3
  }
  tags = local.common_tags
}

resource "aws_lb_listener" "http" {
  count             = var.enable_aws ? 1 : 0
  load_balancer_arn = aws_lb.agent[0].arn
  port              = 80
  protocol          = "HTTP"
  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.agent[0].arn
  }
}

resource "aws_ecs_task_definition" "agent" {
  count                    = var.enable_aws ? 1 : 0
  family                   = "${local.name_prefix}-agent"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = var.task_cpu
  memory                   = var.task_memory
  execution_role_arn       = aws_iam_role.ecs_execution[0].arn
  task_role_arn            = aws_iam_role.ecs_task[0].arn

  container_definitions = jsonencode([
    {
      name      = "agent"
      image     = var.agent_image
      essential = true
      portMappings = [
        { containerPort = 8000, hostPort = 8000, protocol = "tcp" }
      ]
      environment = [
        { name = "AWS_REGION", value = var.aws_region },
        { name = "BEDROCK_MODEL_ID", value = var.bedrock_model_id },
        { name = "WAREHOUSE_TYPE", value = var.warehouse_type }
      ]
      secrets = [
        { name = "LANGFUSE_PUBLIC_KEY", valueFrom = "${aws_secretsmanager_secret.langfuse[0].arn}:LANGFUSE_PUBLIC_KEY::" },
        { name = "LANGFUSE_SECRET_KEY", valueFrom = "${aws_secretsmanager_secret.langfuse[0].arn}:LANGFUSE_SECRET_KEY::" }
      ]
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          awslogs-group         = aws_cloudwatch_log_group.agent[0].name
          awslogs-region        = var.aws_region
          awslogs-stream-prefix = "ecs"
        }
      }
    }
  ])
  tags = local.common_tags
}

resource "aws_ecs_service" "agent" {
  count           = var.enable_aws ? 1 : 0
  name            = "${local.name_prefix}-agent"
  cluster         = aws_ecs_cluster.main[0].id
  task_definition = aws_ecs_task_definition.agent[0].arn
  desired_count   = var.desired_count
  launch_type     = "FARGATE"

  network_configuration {
    subnets          = aws_subnet.private[*].id
    security_groups  = [aws_security_group.tasks[0].id]
    assign_public_ip = false
  }

  load_balancer {
    target_group_arn = aws_lb_target_group.agent[0].arn
    container_name   = "agent"
    container_port   = 8000
  }
  tags = local.common_tags
}

# =============================================================================
# Azure Stack: Container Apps + Key Vault + Managed Identity (optional)
# =============================================================================

resource "azurerm_resource_group" "main" {
  count    = var.enable_azure ? 1 : 0
  name     = "${local.name_prefix}-rg"
  location = var.azure_location
  tags     = local.common_tags
}

resource "azurerm_log_analytics_workspace" "main" {
  count               = var.enable_azure ? 1 : 0
  name                = "${local.name_prefix}-law"
  location            = azurerm_resource_group.main[0].location
  resource_group_name = azurerm_resource_group.main[0].name
  sku                 = "PerGB2018"
  retention_in_days   = 30
  tags                = local.common_tags
}

resource "azurerm_container_app_environment" "main" {
  count                      = var.enable_azure ? 1 : 0
  name                       = "${local.name_prefix}-aca-env"
  location                   = azurerm_resource_group.main[0].location
  resource_group_name        = azurerm_resource_group.main[0].name
  log_analytics_workspace_id = azurerm_log_analytics_workspace.main[0].id
  tags                       = local.common_tags
}

resource "azurerm_container_app" "agent" {
  count                        = var.enable_azure ? 1 : 0
  name                         = "${local.name_prefix}-agent"
  container_app_environment_id = azurerm_container_app_environment.main[0].id
  resource_group_name          = azurerm_resource_group.main[0].name
  revision_mode                = "Multiple"

  identity {
    type = "SystemAssigned"
  }

  template {
    container {
      name   = "agent"
      image  = var.agent_image
      cpu    = 0.5
      memory = "1Gi"
      env {
        name  = "WAREHOUSE_TYPE"
        value = var.warehouse_type
      }
      env {
        name  = "LANGFUSE_HOST"
        value = var.langfuse_host
      }
    }
  }

  ingress {
    external_enabled = true
    target_port      = 8000
    traffic_weight {
      percentage      = 100
      latest_revision = true
    }
  }
  tags = local.common_tags
}
