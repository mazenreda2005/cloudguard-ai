# Optional: one virtual machine that runs the Compose stack. Off by default.
# It accepts no inbound connections. People reach it through Session Manager port forwarding.

locals {
  instances = var.create_instance ? 1 : 0
}

data "aws_ssm_parameter" "ami" {
  count = local.instances
  name  = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64"
}

data "aws_availability_zones" "available" {
  count = local.instances
  state = "available"
}

resource "aws_vpc" "app" {
  count                = local.instances
  cidr_block           = "10.40.0.0/24"
  enable_dns_support   = true
  enable_dns_hostnames = true
  tags                 = { Name = "cloudguard" }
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

resource "aws_subnet" "app" {
  count             = local.instances
  vpc_id            = aws_vpc.app[0].id
  cidr_block        = "10.40.0.0/26"
  availability_zone = data.aws_availability_zones.available[0].names[0]
  tags              = { Name = "cloudguard" }
}

resource "aws_route_table" "app" {
  count  = local.instances
  vpc_id = aws_vpc.app[0].id
  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.app[0].id
  }
}

resource "aws_route_table_association" "app" {
  count          = local.instances
  subnet_id      = aws_subnet.app[0].id
  route_table_id = aws_route_table.app[0].id
}

resource "aws_security_group" "app" {
  count       = local.instances
  name        = "cloudguard-app"
  description = "No inbound access. Outbound HTTPS only."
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

# Only attached when there is an instance to manage.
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

resource "aws_instance" "app" {
  count                  = local.instances
  ami                    = data.aws_ssm_parameter.ami[0].insecure_value
  instance_type          = var.instance_type
  subnet_id              = aws_subnet.app[0].id
  vpc_security_group_ids = [aws_security_group.app[0].id]
  iam_instance_profile   = aws_iam_instance_profile.app[0].name
  # Needed for outbound traffic. A NAT gateway would cost more than the instance, and nothing is open inbound.
  associate_public_ip_address = true
  monitoring                  = false
  user_data                   = file("${path.module}/instance-setup.sh")

  metadata_options {
    http_tokens = "required"
    # Containers are one hop further away. The scan worker has no route out, so it cannot reach the role.
    http_put_response_hop_limit = 2
  }

  root_block_device {
    volume_type = "gp3"
    volume_size = 30
    encrypted   = true
  }

  lifecycle {
    ignore_changes = [ami]
  }

  tags = { Name = "cloudguard" }
}
