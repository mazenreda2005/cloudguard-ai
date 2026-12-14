locals {
  services = {
    redis   = 6379
    grafana = 3000
  }
}

resource "aws_security_group" "tools" {
  name        = "tools"
  description = "Internal tools"

  dynamic "ingress" {
    for_each = local.services
    content {
      description      = ingress.key
      from_port        = ingress.value
      to_port          = ingress.value
      protocol         = "tcp"
      ipv6_cidr_blocks = ["::/0"]
    }
  }
}
