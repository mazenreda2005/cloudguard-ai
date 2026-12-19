terraform {
  required_version = ">= 1.15"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.75"
    }
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.7"
    }

  }
  # State stays on your machine and contains no secrets. For a team, move it to an encrypted S3 backend.
}

provider "aws" {
  region = var.region
  # Stops an apply against the wrong account.
  allowed_account_ids = [var.account_id]
  default_tags {
    tags = {
      Project   = "cloudguard"
      ManagedBy = "terraform"
    }
  }
}
