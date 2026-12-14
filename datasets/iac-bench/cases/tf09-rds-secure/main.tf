variable "expose_database" {
  type    = bool
  default = false
}

resource "aws_db_instance" "billing" {
  identifier                  = "billing"
  engine                      = "postgres"
  instance_class              = "db.t3.micro"
  allocated_storage           = 20
  username                    = "billing"
  manage_master_user_password = true
  publicly_accessible         = var.expose_database
  storage_encrypted           = true
  backup_retention_period     = 14
  deletion_protection         = true
  skip_final_snapshot         = false
  final_snapshot_identifier   = "billing-final"
}
