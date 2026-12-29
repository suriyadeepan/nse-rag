# F007: smallest practical EC2 + EBS environment for NSE RAG (R001-R004, R006).
# IAM: EC2 instance role with read-only Secrets Manager access to nse-rag/*
# only (plan A011, supersedes A003). SSH ingress is open to 0.0.0.0/0
# per explicit operator override 2026-12-18 — this deviates from R001 and
# is recorded in docs/007-aws-infrastructure-plan.md (A002).

data "aws_caller_identity" "current" {}

data "aws_ami" "ubuntu" {
  # F08.2 A010: pinned to the AMI in state (ami-07a348a62693d5f3f) so `most_recent`
  # drift cannot force instance replacement. Bump deliberately in a separate change.
  most_recent = false
  owners      = ["099720109477"] # Canonical

  filter {
    name   = "image-id"
    values = ["ami-07a348a62693d5f3f"]
  }

  filter {
    name   = "name"
    values = ["ubuntu/images/hvm-ssd-gp3/ubuntu-noble-24.04-amd64-server-*"]
  }

  filter {
    name   = "virtualization-type"
    values = ["hvm"]
  }

  filter {
    name   = "architecture"
    values = ["x86_64"]
  }

  filter {
    name   = "root-device-type"
    values = ["ebs"]
  }
}

data "aws_vpc" "default" {
  default = true
}

data "aws_subnet" "default" {
  vpc_id            = data.aws_vpc.default.id
  availability_zone = var.availability_zone
}

resource "aws_key_pair" "this" {
  key_name   = var.key_name
  public_key = file(pathexpand(var.ssh_public_key_path))
}

resource "aws_security_group" "ssh" {
  name        = "nse-rag-f007-ssh"
  description = "F007 SSH access (operator override: open, see plan A002)" # unchanged: ForceNew, F08.2 A010 no-replacement constraint
  vpc_id      = data.aws_vpc.default.id

  ingress {
    description = "SSH - trusted operator CIDR only (F08.2 A007; replaces 2026-12-18 0.0.0.0/0 override)"
    from_port   = 22
    to_port     = 22
    protocol    = "tcp"
    cidr_blocks = [var.ssh_ingress_cidr]
  }

  ingress {
    description = "F08.2 HTTPS API via Caddy (reverse proxy to loopback FastAPI)"
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  ingress {
    description = "F08.2 HTTP: ACME http-01 validation + redirect to HTTPS (no Authorization forwarded over HTTP)"
    from_port   = 80
    to_port     = 80
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  egress {
    description = "Allow all outbound (apt, uv, rsync during F007 litmus)"
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

# F08.2 R001: stable public IPv4 (Elastic IP) for the HTTPS endpoint.
# Charged in-use and idle (~$0.005/hr, VPC pricing) — A001 approved 2026-12-21.
resource "aws_eip" "this" {
  domain = "vpc"
  tags = {
    Name = "nse-rag-f082"
  }
}

resource "aws_eip_association" "this" {
  instance_id   = aws_instance.this.id
  allocation_id = aws_eip.this.id
}

# F08.1 R005: peer-only API ingress. Inactive until peer_sg_id is set to a
# verified peer SG (count=0 by default). Never 0.0.0.0/0.
resource "aws_security_group_rule" "peer_api" {
  count = var.peer_sg_id != "" ? 1 : 0

  type                     = "ingress"
  from_port                = 8000
  to_port                  = 8000
  protocol                 = "tcp"
  security_group_id        = aws_security_group.ssh.id
  source_security_group_id = var.peer_sg_id
  description              = "F08.1 private API from verified peer SG only"
}

resource "aws_ebs_volume" "data" {
  availability_zone = var.availability_zone
  size              = var.data_volume_size_gib
  type              = "gp3"
  encrypted         = true

  tags = {
    Name = "nse-rag-f007-data"
  }

  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_instance" "this" {
  ami                         = data.aws_ami.ubuntu.id
  instance_type               = var.instance_type
  key_name                    = aws_key_pair.this.key_name
  iam_instance_profile        = aws_iam_instance_profile.ec2.name
  subnet_id                   = data.aws_subnet.default.id
  vpc_security_group_ids      = [aws_security_group.ssh.id]
  associate_public_ip_address = true # F08.2 recovery: matches launched instance state; Elastic IP association provides the stable public IPv4 (config false forced replacement)

  root_block_device {
    volume_size           = var.root_volume_size_gib
    volume_type           = "gp3"
    encrypted             = true
    delete_on_termination = true
  }

  metadata_options {
    http_endpoint               = "enabled"
    http_tokens                 = "required"
    http_put_response_hop_limit = 2 # F07.2: containers need hop 2 to reach IMDSv2 (hop-1 PUT timed out in container, verified on EC2 2026-12-18)
  }

  user_data = <<-EOT
    #!/bin/bash
    set -euo pipefail
    MOUNT_POINT="${var.data_mount_point}"
    # Nitro instances expose EBS as NVMe (e.g. nvme1n1), not /dev/sdf.
    # F007 live bug 2026-12-18: /dev/sdf script failed, volume stayed blank.
    ROOT_DISK=$(lsblk -no PKNAME "$(findmnt -n -o SOURCE /)" | head -1)
    DEVICE=""
    for i in $(seq 1 30); do
      for CAND in /dev/nvme1n1 /dev/nvme2n1 /dev/nvme3n1 /dev/sdf /dev/sdh; do
        if [ -b "$CAND" ] && [ "$(basename "$CAND")" != "$ROOT_DISK" ]; then
          DEVICE="$CAND"
          break
        fi
      done
      [ -n "$DEVICE" ] && break
      sleep 1
    done
    [ -n "$DEVICE" ] || { echo "data volume device not found" >&2; exit 1; }
    mkdir -p "$MOUNT_POINT"
    if ! blkid "$DEVICE" >/dev/null 2>&1; then
      mkfs.ext4 -q "$DEVICE"
    fi
    UUID=$(blkid -s UUID -o value "$DEVICE")
    grep -q "$UUID" /etc/fstab || echo "UUID=$UUID $MOUNT_POINT ext4 defaults,nofail 0 2" >> /etc/fstab
    mount "$MOUNT_POINT" || mount -a
    chown ubuntu:ubuntu "$MOUNT_POINT"
  EOT

  tags = {
    Name = "nse-rag-f007"
  }
}

resource "aws_volume_attachment" "data" {
  device_name = "/dev/sdf"
  volume_id   = aws_ebs_volume.data.id
  instance_id = aws_instance.this.id
  # Standalone aws_ebs_volume is not deleted with the instance (A004).
  stop_instance_before_detaching = true
}

# --- R006/A011: Secrets Manager + read-only EC2 instance role ---------------
# Terraform creates the empty secret containers only. Secret VALUES are
# seeded out-of-band by the operator from the local (gitignored) .env via
# the AWS CLI on the operator machine, so values never enter Terraform
# state/code/Git and .env is never copied to EC2.
resource "aws_secretsmanager_secret" "app" {
  for_each = var.secret_names

  name                    = each.value
  description             = "NSE RAG runtime credential (value seeded out-of-band; see docs/007-aws-infrastructure-plan.md A011)"
  recovery_window_in_days = 7
}

resource "aws_iam_role" "ec2" {
  name = "nse-rag-f007-ec2"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "AllowEC2AssumeRole"
      Effect    = "Allow"
      Principal = { Service = "ec2.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

# Least privilege: GetSecretValue only, only on nse-rag/* secrets in this
# region/account. The trailing /* covers Secrets Manager's random ARN
# suffix (e.g. ...:secret:nse-rag/openai-api-key-AbCdEf). No write/delete,
# no ListSecrets, no other services.
# Inline role policy (not a managed policy): the operator user lacks
# iam:CreatePolicy (apply failure 2026-12-18, see journal), while
# iam:PutRolePolicy on this role is the authorized path. Same policy
# document/scope as the abandoned managed-policy design.
resource "aws_iam_role_policy" "secrets_read" {
  name = "nse-rag-f007-secrets-read"
  role = aws_iam_role.ec2.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid      = "AllowGetNseRagSecrets"
      Effect   = "Allow"
      Action   = ["secretsmanager:GetSecretValue"]
      Resource = ["arn:aws:secretsmanager:${var.region}:${data.aws_caller_identity.current.account_id}:secret:nse-rag/*"]
    }]
  })
}

resource "aws_iam_instance_profile" "ec2" {
  name = "nse-rag-f007-ec2"
  role = aws_iam_role.ec2.name
}

# --- F07.2: private ECR repo + read-only pull for the existing EC2 role ----
# Inline role policy (same pattern as secrets_read, A012): the operator user
# cannot create managed policies. Pull/auth only, only on this repository
# (GetAuthorizationToken is the one action AWS requires on "*").
resource "aws_ecr_repository" "app" {
  name                 = "nse-rag"
  image_tag_mutability = "IMMUTABLE"

  image_scanning_configuration {
    scan_on_push = true
  }

  force_delete = false

  tags = {
    Feature = "F07.2"
  }
}

resource "aws_iam_role_policy" "ecr_pull" {
  name = "nse-rag-f008-ecr-pull"
  role = aws_iam_role.ec2.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "AllowEcrAuth"
        Effect   = "Allow"
        Action   = ["ecr:GetAuthorizationToken"]
        Resource = ["*"]
      },
      {
        Sid    = "AllowEcrPullAppRepo"
        Effect = "Allow"
        Action = [
          "ecr:BatchCheckLayerAvailability",
          "ecr:BatchGetImage",
          "ecr:GetDownloadUrlForLayer",
        ]
        Resource = [aws_ecr_repository.app.arn]
      },
    ]
  })
}

# --- F10.5: dedicated Qdrant data volume (A002) ---------------------------
# Separate 8 GiB gp3 volume mounted at /qdrant/storage on the instance
# (OS mount + fstab done over SSH at deploy time; user_data does not
# re-run on an existing instance). Root + F007 data volumes untouched.
resource "aws_ebs_volume" "qdrant" {
  availability_zone = var.availability_zone
  # F10.5 operator decision 2026-12-29: 40 GiB permanent (was 8 GiB).
  size = 40
  type              = "gp3"
  encrypted         = true

  tags = {
    Name = "nse-rag-f105-qdrant"
  }

  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_volume_attachment" "qdrant" {
  # /dev/sdf is the F007 data volume; next free letter for Qdrant (F10.5).
  device_name = "/dev/sdg"
  volume_id   = aws_ebs_volume.qdrant.id
  instance_id = aws_instance.this.id
}

# --- F10.5: Qdrant snapshot backups in S3 (outside the data volume) -----
resource "aws_s3_bucket" "qdrant_backups" {
  bucket = "nse-rag-f105-qdrant-backups-${data.aws_caller_identity.current.account_id}"
}

resource "aws_s3_bucket_versioning" "qdrant_backups" {
  bucket = aws_s3_bucket.qdrant_backups.id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "qdrant_backups" {
  bucket = aws_s3_bucket.qdrant_backups.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_public_access_block" "qdrant_backups" {
  bucket                  = aws_s3_bucket.qdrant_backups.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# EC2 role may read snapshots back for a restore; writes happen from the
# operator machine. No other S3 access.
resource "aws_iam_role_policy" "qdrant_backup_read" {
  name = "nse-rag-f105-qdrant-backup-read"
  role = aws_iam_role.ec2.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "AllowQdrantBackupList"
        Effect   = "Allow"
        Action   = ["s3:ListBucket"]
        Resource = [aws_s3_bucket.qdrant_backups.arn]
      },
      {
        Sid      = "AllowQdrantBackupRead"
        Effect   = "Allow"
        Action   = ["s3:GetObject"]
        Resource = ["${aws_s3_bucket.qdrant_backups.arn}/*"]
      },
    ]
  })
}
