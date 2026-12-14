resource "aws_instance" "worker" {
  ami           = "ami-0abcdef1234567890"
  instance_type = "t3.micro"
}

resource "aws_ebs_volume" "scratch" {
  availability_zone = "eu-north-1a"
  size              = 40
}

resource "aws_instance" "hardened" {
  ami           = "ami-0abcdef1234567890"
  instance_type = "t3.micro"

  metadata_options {
    http_endpoint = "enabled"
    http_tokens   = "required"
  }

  root_block_device {
    encrypted = true
  }
}

resource "aws_ebs_volume" "archive" {
  availability_zone = "eu-north-1a"
  size              = 40
  encrypted         = true
}
