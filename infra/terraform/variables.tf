variable "region" {
  description = "AWS region for the single EC2 deployment (F007 A001)."
  type        = string
  default     = "ap-south-1"
}

variable "availability_zone" {
  description = "Availability zone within var.region for instance and data volume."
  type        = string
  default     = "ap-south-1a"
}

variable "instance_type" {
  description = "EC2 instance type; x86_64 Linux compatibility baseline (R001)."
  type        = string
  default     = "t3.medium" # F10.5 A001: upgraded from t3.small (plans show drift until tfvars/apply)
}

variable "key_name" {
  description = "Name of the EC2 key pair created from ssh_public_key_path."
  type        = string
  default     = "nse-rag-f007"
}

variable "ssh_public_key_path" {
  description = "Path to the SSH public key file (private key never leaves the operator machine). Set in gitignored terraform.tfvars."
  type        = string
  default     = "~/.ssh/id_ed25519_nse_aws.pub"
}

variable "root_volume_size_gib" {
  description = "Root gp3 volume size in GiB (F007 A004)."
  type        = number
  default     = 10
}

variable "data_volume_size_gib" {
  description = "Persistent data gp3 volume size in GiB (F007 A004); corpus measured 2.8 GiB at plan time."
  type        = number
  default     = 12
}

variable "data_mount_point" {
  description = "Stable mount point for the persistent data volume (R002)."
  type        = string
  default     = "/mnt/nse-rag-data"
}

variable "secret_names" {
  description = "Secrets Manager secret names (empty containers created by Terraform; values are seeded out-of-band from the operator's local .env and never enter Terraform state, Git, or the EC2 instance as a file). The instance role may only GetSecretValue on nse-rag/* (R006/A011)."
  type        = set(string)
  default = [
    "nse-rag/openai-api-key",
    "nse-rag/cohere-api-key",
    "nse-rag/api-key",
    "nse-rag/api-key-sha256",
    "nse-rag/opencode-api-key", # F10.5 A005: query-time embedding on EC2; value seeded out-of-band
  ]
}

variable "peer_sg_id" {
  description = "F08.1: verified NSE Intelligence security group ID for the private API ingress rule. Empty (default) = rule inactive; never set to a permissive source. Requires explicit approval + verified peer VPC/region before use."
  type        = string
  default     = ""
}

variable "ssh_ingress_cidr" {
  description = "F08.2: trusted operator CIDR for SSH ingress (set in gitignored terraform.tfvars). Never 0.0.0.0/0."
  type        = string
  default     = ""
}
