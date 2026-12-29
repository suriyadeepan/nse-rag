output "region" {
  description = "Region the stack is planned/deployed in."
  value       = var.region
}

output "instance_id" {
  value = aws_instance.this.id
}

output "ami_id" {
  value = data.aws_ami.ubuntu.id
}

output "ami_name" {
  value = data.aws_ami.ubuntu.name
}

output "public_ip" {
  value = aws_instance.this.public_ip
}

output "public_dns" {
  value = aws_instance.this.public_dns
}

output "availability_zone" {
  value = var.availability_zone
}

output "data_volume_id" {
  value = aws_ebs_volume.data.id
}

output "data_mount_point" {
  value = var.data_mount_point
}

output "ssh_command" {
  description = "SSH using the dedicated local private key (never committed)."
  value       = "ssh -i ~/.ssh/id_ed25519_nse_aws ubuntu@${aws_eip.this.public_ip}"
}

output "instance_role_name" {
  value = aws_iam_role.ec2.name
}

output "secret_names" {
  description = "Secrets Manager secret names to seed out-of-band from the local .env (values never in Terraform)."
  value       = sort(tolist(var.secret_names))
}

output "secrets_read_inline_policy_name" {
  value = aws_iam_role_policy.secrets_read.name
}

output "ecr_repository_url" {
  description = "Private ECR repository for the F07.2 application image."
  value       = aws_ecr_repository.app.repository_url
}

output "ecr_pull_inline_policy_name" {
  value = aws_iam_role_policy.ecr_pull.name
}

output "private_ip" {
  description = "F08.1: VPC-private endpoint address for peer consumption (bind target on activation)."
  value       = aws_instance.this.private_ip
}

output "private_dns" {
  description = "F08.1: VPC-private DNS name for peer consumption."
  value       = aws_instance.this.private_dns
}

output "elastic_ip" {
  description = "F08.2: stable public HTTPS endpoint address."
  value       = aws_eip.this.public_ip
}

output "https_endpoint" {
  description = "F08.2: public HTTPS endpoint (Bearer auth required except /health)."
  value       = "https://${aws_eip.this.public_ip}"
}

output "qdrant_volume_id" {
  description = "F10.5: dedicated Qdrant gp3 volume (mount at /qdrant/storage)."
  value       = aws_ebs_volume.qdrant.id
}

output "qdrant_backup_bucket" {
  description = "F10.5: S3 bucket holding Qdrant snapshots outside the data volume."
  value       = aws_s3_bucket.qdrant_backups.id
}
