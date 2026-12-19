# Optional: the application stack in its own VPC. Off by default; set create_instance = true.
#
#   public subnet  (eu-north-1a)          NAT gateway only; nothing else has a public address
#   private subnet (eu-north-1a and 1b)   internal load balancer, Auto Scaling instances, RDS
#
# Nothing accepts connections from the internet. People reach the load balancer through a Session Manager tunnel
# that runs through one of the instances (scripts/open-dashboard.ps1).

locals {
  instances = var.create_instance ? 1 : 0
  zones     = var.create_instance ? slice(data.aws_availability_zones.available[0].names, 0, 2) : []
  private   = { for index, zone in local.zones : zone => cidrsubnet("10.40.0.0/24", 2, index + 2) }
  tags      = { Name = "cloudguard", Project = "cloudguard" }
  params    = "/cloudguard"
}

data "aws_ssm_parameter" "ami" {
  count = local.instances
  name  = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64"
}

data "aws_availability_zones" "available" {
  count = local.instances
  state = "available"
}

# --- network ---------------------------------------------------------------------------------

resource "aws_vpc" "app" {
  count                = local.instances
  cidr_block           = "10.40.0.0/24"
  enable_dns_support   = true
  enable_dns_hostnames = true
  tags                 = local.tags
}

# An unmanaged default group would allow traffic between its members.
resource "aws_default_security_group" "closed" {
  count  = local.instances
  vpc_id = aws_vpc.app[0].id
}

resource "aws_internet_gateway" "app" {
  count  = local.instances
  vpc_id = aws_vpc.app[0].id
}

# Public subnet: holds the NAT gateway and nothing else.
resource "aws_subnet" "app" {
  count             = local.instances
  vpc_id            = aws_vpc.app[0].id
  cidr_block        = "10.40.0.0/26"
  availability_zone = local.zones[0]
  tags              = merge(local.tags, { Name = "cloudguard-public", Tier = "public" })
}

resource "aws_route_table" "app" {
  count  = local.instances
  vpc_id = aws_vpc.app[0].id
  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.app[0].id
  }
  tags = merge(local.tags, { Name = "cloudguard-public" })
}

resource "aws_route_table_association" "app" {
  count          = local.instances
  subnet_id      = aws_subnet.app[0].id
  route_table_id = aws_route_table.app[0].id
}

# Private subnets, one per zone: 10.40.0.128/26 and 10.40.0.192/26.
resource "aws_subnet" "private" {
  for_each          = local.private
  vpc_id            = aws_vpc.app[0].id
  cidr_block        = each.value
  availability_zone = each.key
  tags              = merge(local.tags, { Name = "cloudguard-private-${each.key}", Tier = "private" })
}

# One NAT gateway, in one zone. A second would remove that zone as a single point of failure for outbound traffic
# (image builds, AWS APIs) but doubles its cost; running instances keep serving if it fails.
resource "aws_eip" "nat" {
  count  = local.instances
  domain = "vpc"
  tags   = local.tags
}

resource "aws_nat_gateway" "app" {
  count         = local.instances
  allocation_id = aws_eip.nat[0].id
  subnet_id     = aws_subnet.app[0].id
  tags          = local.tags
  depends_on    = [aws_internet_gateway.app]
}

resource "aws_route_table" "private" {
  count  = local.instances
  vpc_id = aws_vpc.app[0].id
  route {
    cidr_block     = "0.0.0.0/0"
    nat_gateway_id = aws_nat_gateway.app[0].id
  }
  tags = merge(local.tags, { Name = "cloudguard-private" })
}

resource "aws_route_table_association" "private" {
  for_each       = aws_subnet.private
  subnet_id      = each.value.id
  route_table_id = aws_route_table.private[0].id
}

# S3 traffic from the private subnets stays inside AWS and does not pay NAT data charges.
resource "aws_vpc_endpoint" "s3" {
  count             = local.instances
  vpc_id            = aws_vpc.app[0].id
  service_name      = "com.amazonaws.${var.region}.s3"
  vpc_endpoint_type = "Gateway"
  route_table_ids   = [aws_route_table.private[0].id]
  tags              = local.tags
}

# --- security groups: each opens one port to one source --------------------------------------

resource "aws_security_group" "app" {
  count       = local.instances
  name        = "cloudguard-app"
  description = "No inbound access. Outbound HTTPS only."
  vpc_id      = aws_vpc.app[0].id
}

resource "aws_security_group" "alb" {
  count       = local.instances
  name        = "cloudguard-alb"
  description = "Internal load balancer: HTTP from the application instances only"
  vpc_id      = aws_vpc.app[0].id
}

resource "aws_security_group" "db" {
  count       = local.instances
  name        = "cloudguard-db"
  description = "PostgreSQL from the application instances only"
  vpc_id      = aws_vpc.app[0].id
}

resource "aws_vpc_security_group_egress_rule" "https" {
  count             = local.instances
  security_group_id = aws_security_group.app[0].id
  description       = "AWS APIs, package and container registries"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
  cidr_ipv4         = "0.0.0.0/0"
}

resource "aws_vpc_security_group_ingress_rule" "app_from_alb" {
  count                        = local.instances
  security_group_id            = aws_security_group.app[0].id
  description                  = "Web container, from the load balancer"
  ip_protocol                  = "tcp"
  from_port                    = 5173
  to_port                      = 5173
  referenced_security_group_id = aws_security_group.alb[0].id
}

resource "aws_vpc_security_group_egress_rule" "app_to_db" {
  count                        = local.instances
  security_group_id            = aws_security_group.app[0].id
  description                  = "PostgreSQL on RDS"
  ip_protocol                  = "tcp"
  from_port                    = 5432
  to_port                      = 5432
  referenced_security_group_id = aws_security_group.db[0].id
}

resource "aws_vpc_security_group_egress_rule" "app_to_alb" {
  count                        = local.instances
  security_group_id            = aws_security_group.app[0].id
  description                  = "Session Manager tunnels and load tests to the load balancer"
  ip_protocol                  = "tcp"
  from_port                    = 80
  to_port                      = 80
  referenced_security_group_id = aws_security_group.alb[0].id
}

resource "aws_vpc_security_group_ingress_rule" "alb_from_app" {
  count                        = local.instances
  security_group_id            = aws_security_group.alb[0].id
  description                  = "HTTP from Session Manager tunnels on the instances"
  ip_protocol                  = "tcp"
  from_port                    = 80
  to_port                      = 80
  referenced_security_group_id = aws_security_group.app[0].id
}

resource "aws_vpc_security_group_egress_rule" "alb_to_app" {
  count                        = local.instances
  security_group_id            = aws_security_group.alb[0].id
  description                  = "Forward to the web containers"
  ip_protocol                  = "tcp"
  from_port                    = 5173
  to_port                      = 5173
  referenced_security_group_id = aws_security_group.app[0].id
}

resource "aws_vpc_security_group_ingress_rule" "db_from_app" {
  count                        = local.instances
  security_group_id            = aws_security_group.db[0].id
  description                  = "PostgreSQL from the application instances"
  ip_protocol                  = "tcp"
  from_port                    = 5432
  to_port                      = 5432
  referenced_security_group_id = aws_security_group.app[0].id
}

# --- database: shared by every instance -------------------------------------------------------

resource "aws_db_subnet_group" "app" {
  count      = local.instances
  name       = "cloudguard"
  subnet_ids = [for subnet in aws_subnet.private : subnet.id]
  tags       = local.tags
}

resource "aws_db_instance" "app" {
  count                       = local.instances
  identifier                  = "cloudguard"
  engine                      = "postgres"
  engine_version              = "17"
  instance_class              = var.db_instance_class
  allocated_storage           = 20
  storage_type                = "gp3"
  storage_encrypted           = true
  db_name                     = "cloudguard"
  username                    = "cloudguard"
  manage_master_user_password = true # RDS keeps it in Secrets Manager; it never enters Terraform state
  db_subnet_group_name        = aws_db_subnet_group.app[0].name
  vpc_security_group_ids      = [aws_security_group.db[0].id]
  publicly_accessible         = false
  multi_az                    = var.db_multi_az
  backup_retention_period     = 1
  copy_tags_to_snapshot       = true
  auto_minor_version_upgrade  = true
  apply_immediately           = true
  deletion_protection         = false # a course project, removed with terraform destroy
  skip_final_snapshot         = true
  tags                        = local.tags
}

# --- load balancer ----------------------------------------------------------------------------

resource "aws_lb" "app" {
  count                      = local.instances
  name                       = "cloudguard"
  internal                   = true
  load_balancer_type         = "application"
  security_groups            = [aws_security_group.alb[0].id]
  subnets                    = [for subnet in aws_subnet.private : subnet.id]
  drop_invalid_header_fields = true
  idle_timeout               = 120
  tags                       = local.tags
}

resource "aws_lb_target_group" "web" {
  count                = local.instances
  name                 = "cloudguard-web"
  port                 = 5173
  protocol             = "HTTP"
  vpc_id               = aws_vpc.app[0].id
  deregistration_delay = 30

  # Passes through nginx to the API, so a target is healthy only when both answer. The API does not log it.
  health_check {
    path                = "/api/v1/health"
    matcher             = "200"
    interval            = 15
    healthy_threshold   = 2
    unhealthy_threshold = 3
  }
  tags = local.tags
}

resource "aws_lb_listener" "http" {
  count             = local.instances
  load_balancer_arn = aws_lb.app[0].arn
  port              = 80
  protocol          = "HTTP"
  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.web[0].arn
  }
}

# --- instances --------------------------------------------------------------------------------

# Only attached when there are instances to manage.
resource "aws_iam_role_policy_attachment" "session_manager" {
  count      = local.instances
  role       = aws_iam_role.app.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_instance_profile" "app" {
  count = local.instances
  name  = "cloudguard-app"
  role  = aws_iam_role.app.name
}

resource "aws_launch_template" "app" {
  count                  = local.instances
  name                   = "cloudguard"
  image_id               = data.aws_ssm_parameter.ami[0].insecure_value
  instance_type          = var.instance_type
  vpc_security_group_ids = [aws_security_group.app[0].id]
  update_default_version = true
  user_data = base64encode(templatefile("${path.module}/app-setup.sh.tftpl", {
    region           = var.region
    bucket           = aws_s3_bucket.artifacts.bucket
    db_host          = aws_db_instance.app[0].address
    db_secret_arn    = aws_db_instance.app[0].master_user_secret[0].secret_arn
    parameter_prefix = local.params
  }))

  iam_instance_profile {
    name = aws_iam_instance_profile.app[0].name
  }

  metadata_options {
    http_endpoint = "enabled"
    http_tokens   = "required"
    # Containers are one hop further away. The scan worker has no route out, so it cannot reach the role.
    http_put_response_hop_limit = 2
  }

  block_device_mappings {
    device_name = "/dev/xvda"
    ebs {
      volume_type           = "gp3"
      volume_size           = 30
      encrypted             = true
      delete_on_termination = true
    }
  }

  monitoring {
    enabled = false
  }

  tag_specifications {
    resource_type = "instance"
    tags          = local.tags
  }
  tag_specifications {
    resource_type = "volume"
    tags          = local.tags
  }
}

resource "aws_autoscaling_group" "app" {
  count                     = local.instances
  name                      = "cloudguard"
  min_size                  = var.asg_min
  max_size                  = var.asg_max
  desired_capacity          = var.asg_min
  vpc_zone_identifier       = [for subnet in aws_subnet.private : subnet.id]
  target_group_arns         = [aws_lb_target_group.web[0].arn]
  health_check_type         = "ELB"
  health_check_grace_period = 1800 # a new instance builds its images first, about 15 minutes
  default_instance_warmup   = 1200
  enabled_metrics           = ["GroupInServiceInstances", "GroupDesiredCapacity", "GroupPendingInstances"]

  launch_template {
    id      = aws_launch_template.app[0].id
    version = aws_launch_template.app[0].latest_version
  }

  tag {
    key                 = "Name"
    value               = "cloudguard"
    propagate_at_launch = true
  }

  # The idle-stop Lambda sets these to 0, and scaling changes the desired count.
  lifecycle {
    ignore_changes = [desired_capacity, min_size]
  }
}

# Adds instances when the average CPU of the group stays above the target; scans and evaluations are CPU-bound.
resource "aws_autoscaling_policy" "cpu" {
  count                  = local.instances
  name                   = "cloudguard-cpu"
  autoscaling_group_name = aws_autoscaling_group.app[0].name
  policy_type            = "TargetTrackingScaling"
  target_tracking_configuration {
    predefined_metric_specification {
      predefined_metric_type = "ASGAverageCPUUtilization"
    }
    target_value = var.scale_cpu_target
  }
}
