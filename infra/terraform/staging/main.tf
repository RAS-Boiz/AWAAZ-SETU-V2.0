# Week-1 staging: one EC2 instance in Mumbai with Docker, an Elastic IP, and four DNS records.
# Move to ECS / RDS / ElastiCache around weeks 9-10.
#
#   cd infra/terraform/staging
#   terraform init && terraform apply -var 'ssh_cidrs=["<your-ip>/32"]' -var 'domain=awaazsetu.in'

terraform {
  required_version = ">= 1.6"
  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 5.0" }
  }
}

provider "aws" {
  region = "ap-south-1"
  default_tags { tags = { project = "awaaz-setu", env = "staging" } }
}

variable "domain" {
  description = "Root domain with a Route 53 hosted zone, e.g. awaazsetu.in"
  type        = string
}

variable "ssh_cidrs" {
  description = "CIDRs allowed to SSH (your team's IPs only)"
  type        = list(string)
}

variable "ssh_public_key" {
  description = "Public key for the ubuntu user"
  type        = string
}

variable "instance_type" {
  type    = string
  default = "t3.large"
}

data "aws_ami" "ubuntu" {
  most_recent = true
  owners      = ["099720109477"] # Canonical
  filter {
    name   = "name"
    values = ["ubuntu/images/hvm-ssd-gp3/ubuntu-noble-24.04-amd64-server-*"]
  }
}

data "aws_route53_zone" "main" {
  name = var.domain
}

resource "aws_key_pair" "staging" {
  key_name   = "awaaz-staging"
  public_key = var.ssh_public_key
}

resource "aws_security_group" "staging" {
  name        = "awaaz-staging"
  description = "HTTP/HTTPS public; SSH from team IPs only"

  ingress {
    from_port   = 80
    to_port     = 80
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }
  ingress {
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }
  ingress {
    from_port   = 22
    to_port     = 22
    protocol    = "tcp"
    cidr_blocks = var.ssh_cidrs
  }
  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

resource "aws_instance" "staging" {
  ami                    = data.aws_ami.ubuntu.id
  instance_type          = var.instance_type
  key_name               = aws_key_pair.staging.key_name
  vpc_security_group_ids = [aws_security_group.staging.id]
  user_data              = file("${path.module}/user-data.sh")

  root_block_device {
    volume_size = 40
    volume_type = "gp3"
    encrypted   = true
  }

  metadata_options { http_tokens = "required" }
  tags = { Name = "awaaz-staging" }
}

resource "aws_eip" "staging" {
  instance = aws_instance.staging.id
  domain   = "vpc"
}

resource "aws_route53_record" "hosts" {
  for_each = toset(["api-staging", "voice-staging", "dash-staging", "speech-staging"])
  zone_id  = data.aws_route53_zone.main.zone_id
  name     = "${each.key}.${var.domain}"
  type     = "A"
  ttl      = 300
  records  = [aws_eip.staging.public_ip]
}

output "staging_ip" {
  value = aws_eip.staging.public_ip
}
