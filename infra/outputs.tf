output "service_url" {
  description = "Cloud Run service URL."
  value       = google_cloud_run_v2_service.vllm_service.uri
}

output "load_balancer_ip" {
  description = "Global IP address for HTTPS Load Balancer when IAP mode is enabled."
  value       = try(google_compute_global_address.vllm[0].address, null)
}

output "load_balancer_url" {
  description = "HTTPS endpoint fronted by IAP when enabled."
  value       = var.enable_iap_laptop_access ? "https://${var.domain_name}" : null
}

output "service_name" {
  description = "Cloud Run service name."
  value       = google_cloud_run_v2_service.vllm_service.name
}

output "service_account_email" {
  description = "Service account used by Cloud Run."
  value       = google_service_account.cloudrun_sa.email
}

output "branch" {
  description = "Branch suffix used for resource names."
  value       = var.branch
}

output "artifact_registry_url" {
  description = "Artifact Registry repository path."
  value       = "${var.region}-docker.pkg.dev/${var.project_id}/${local.repo_name}"
}

output "bucket_name" {
  description = "Optional model cache bucket name."
  value       = try(google_storage_bucket.model_cache[0].name, null)
}
