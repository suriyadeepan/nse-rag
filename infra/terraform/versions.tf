terraform {
  required_version = ">= 1.9"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = ">= 6.0, < 7.0"
    }
  }
}

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      Project     = "nse-rag"
      Feature     = "F007"
      ManagedBy   = "terraform"
      Environment = "poc"
    }
  }
}
