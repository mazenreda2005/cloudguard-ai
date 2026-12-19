variable "account_id" {
  description = "The AWS account this may be deployed to."
  type        = string
  validation {
    condition     = can(regex("^[0-9]{12}$", var.account_id))
    error_message = "Enter the 12-digit account number."
  }
}

variable "region" {
  description = "The project is verified for eu-north-1 only."
  type        = string
  default     = "eu-north-1"
  validation {
    condition     = var.region == "eu-north-1"
    error_message = "Use eu-north-1. Other regions were not checked for model availability or price."
  }
}

variable "create_instance" {
  description = "Also create the VPC, load balancer, Auto Scaling group and database that run the stack. They cost money for every hour they exist."
  type        = bool
  default     = false
}

variable "instance_type" {
  description = "The stack needs 4 GB of memory."
  type        = string
  default     = "t3.medium"
}

variable "log_retention_days" {
  type    = number
  default = 30
}

variable "bedrock_models" {
  description = "Models the application may call through their EU inference profiles."
  type        = set(string)
  default     = ["anthropic.claude-haiku-5-5", "anthropic.claude-sonnet-5-5"]
}

variable "bedrock_regions" {
  description = "Regions the EU inference profiles route to, from: aws bedrock list-inference-profiles --region eu-north-1"
  type        = set(string)
  default     = ["eu-north-1", "eu-west-1", "eu-west-3", "eu-central-1", "eu-south-1", "eu-south-2"]
}

variable "db_instance_class" {
  description = "RDS instance class. The application needs little: one small database shared by all instances."
  type        = string
  default     = "db.t4g.micro"
}

variable "db_multi_az" {
  description = "A standby database in the second zone. Doubles the database cost."
  type        = bool
  default     = false
}

variable "asg_min" {
  type    = number
  default = 1
}

variable "asg_max" {
  type    = number
  default = 3
}

variable "scale_cpu_target" {
  description = "Average CPU of the group, in percent, that target tracking keeps."
  type        = number
  default     = 60
}

variable "team_members" {
  description = "One IAM user is created for each name. Each person sets their own console password."
  type        = set(string)
  default     = []
}
