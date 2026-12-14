variable "db_allowed_cidrs" {
  type    = list(string)
  default = ["0.0.0.0/0"]
}

resource "aws_security_group" "db" {
  name        = "db"
  description = "Database access"
}

resource "aws_security_group_rule" "postgres" {
  type              = "ingress"
  description       = "PostgreSQL"
  from_port         = 5432
  to_port           = 5432
  protocol          = "tcp"
  cidr_blocks       = var.db_allowed_cidrs
  security_group_id = aws_security_group.db.id
}
