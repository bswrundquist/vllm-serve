locals {
  required_apis = [
    "run.googleapis.com",
    "artifactregistry.googleapis.com",
    "iam.googleapis.com",
    "secretmanager.googleapis.com",
    "logging.googleapis.com",
    "compute.googleapis.com",
    "iap.googleapis.com",
    "dns.googleapis.com",
  ]

  full_service_name = "${var.service_name}-${var.branch}"
  repo_name         = "${var.service_name}-repo"
  sa_id             = "${var.service_name}-${var.branch}-sa"
  is_gpu            = var.accelerator_type != "none"

  image = var.image != "" ? var.image : "${var.region}-docker.pkg.dev/${var.project_id}/${local.repo_name}/${local.full_service_name}:latest"

  has_hf_token_secret = trimspace(var.hf_token_secret_name) != ""
  has_gcs_model_path  = trimspace(var.gcs_model_path) != ""

  optional_envs = {
    MAX_MODEL_LEN          = var.max_model_len
    QUANTIZATION           = var.quantization
    MAX_NUM_BATCHED_TOKENS = var.max_num_batched_tokens
    GCS_MODEL_PATH         = var.gcs_model_path
  }

  secure_laptop_access = var.enable_iap_laptop_access
  effective_ingress = local.secure_laptop_access ? "INGRESS_TRAFFIC_INTERNAL_LOAD_BALANCER" : {
    all                               = "INGRESS_TRAFFIC_ALL"
    internal                          = "INGRESS_TRAFFIC_INTERNAL_ONLY"
    internal-and-cloud-load-balancing = "INGRESS_TRAFFIC_INTERNAL_LOAD_BALANCER"
  }[var.ingress]

  iap_enabled = local.secure_laptop_access
  iap_member  = "user:${var.iap_user_email}"

  create_dns_record   = local.secure_laptop_access && trimspace(var.dns_managed_zone) != ""
  enable_ip_allowlist = local.secure_laptop_access && trimspace(var.laptop_ipv4_cidr) != ""

  launch_stage = var.accelerator_type == "nvidia-rtx-pro-6000" ? "BETA" : "GA"
}

data "google_project" "current" {
  project_id = var.project_id
}

resource "google_project_service" "required" {
  for_each = toset(local.required_apis)

  project            = var.project_id
  service            = each.value
  disable_on_destroy = false
}

resource "google_artifact_registry_repository" "docker_repo" {
  location      = var.region
  repository_id = local.repo_name
  description   = "Docker repository for vLLM Cloud Run images"
  format        = "DOCKER"

  cleanup_policy_dry_run = false
  cleanup_policies {
    id     = "keep-recent"
    action = "KEEP"
    most_recent_versions {
      keep_count = 10
    }
  }

  depends_on = [google_project_service.required]
}

resource "google_service_account" "cloudrun_sa" {
  account_id   = local.sa_id
  display_name = "Cloud Run vLLM SA (${var.branch})"

  depends_on = [google_project_service.required]
}

resource "google_project_iam_member" "sa_base_roles" {
  for_each = toset([
    "roles/logging.logWriter",
    "roles/monitoring.metricWriter",
    "roles/artifactregistry.reader",
  ])

  project = var.project_id
  role    = each.value
  member  = "serviceAccount:${google_service_account.cloudrun_sa.email}"
}

resource "google_project_iam_member" "sa_secret_accessor" {
  count = local.has_hf_token_secret ? 1 : 0

  project = var.project_id
  role    = "roles/secretmanager.secretAccessor"
  member  = "serviceAccount:${google_service_account.cloudrun_sa.email}"
}

resource "google_project_iam_member" "sa_storage_viewer" {
  count = local.has_gcs_model_path ? 1 : 0

  project = var.project_id
  role    = "roles/storage.objectViewer"
  member  = "serviceAccount:${google_service_account.cloudrun_sa.email}"
}

resource "google_storage_bucket" "model_cache" {
  count = local.has_gcs_model_path ? 1 : 0

  name                        = "${var.project_id}-vllm-models-${var.branch}"
  location                    = var.region
  uniform_bucket_level_access = true

  lifecycle_rule {
    condition {
      age = 30
    }
    action {
      type = "Delete"
    }
  }
}

resource "google_cloud_run_v2_service" "vllm_service" {
  name                = local.full_service_name
  location            = var.region
  launch_stage        = local.launch_stage
  ingress             = local.effective_ingress
  deletion_protection = false
  template {
    service_account                  = google_service_account.cloudrun_sa.email
    timeout                          = "${var.timeout_seconds}s"
    max_instance_request_concurrency = var.concurrency
    gpu_zonal_redundancy_disabled    = local.is_gpu

    scaling {
      min_instance_count = var.min_instances
      max_instance_count = var.max_instances
    }

    dynamic "node_selector" {
      for_each = local.is_gpu ? [1] : []
      content {
        accelerator = var.accelerator_type
      }
    }

    containers {
      image = local.image

      ports {
        container_port = 8080
      }

      resources {
        limits = merge(
          {
            cpu    = var.cpu
            memory = var.memory
          },
          local.is_gpu ? { "nvidia.com/gpu" = tostring(var.gpu_count) } : {},
        )
        cpu_idle          = false
        startup_cpu_boost = true
      }

      env {
        name  = "MODEL_ID"
        value = var.model_id
      }

      env {
        name  = "TENSOR_PARALLEL_SIZE"
        value = tostring(var.tensor_parallel_size)
      }

      env {
        name  = "GPU_MEMORY_UTILIZATION"
        value = tostring(var.gpu_memory_utilization)
      }

      env {
        name  = "DTYPE"
        value = var.dtype
      }

      env {
        name  = "TRUST_REMOTE_CODE"
        value = tostring(var.trust_remote_code)
      }

      env {
        name  = "ENABLE_PREFIX_CACHING"
        value = tostring(var.enable_prefix_caching)
      }

      dynamic "env" {
        for_each = {
          for name, value in local.optional_envs : name => value if trimspace(value) != ""
        }

        content {
          name  = env.key
          value = env.value
        }
      }

      dynamic "env" {
        for_each = local.has_hf_token_secret ? [1] : []

        content {
          name = "HF_TOKEN"
          value_source {
            secret_key_ref {
              secret  = var.hf_token_secret_name
              version = "latest"
            }
          }
        }
      }

      startup_probe {
        http_get {
          path = "/health"
          port = 8080
        }
        initial_delay_seconds = 10
        period_seconds        = 10
        timeout_seconds       = 5
        failure_threshold     = 60
      }

      liveness_probe {
        http_get {
          path = "/health"
          port = 8080
        }
        period_seconds    = 30
        timeout_seconds   = 5
        failure_threshold = 3
      }
    }
  }

  depends_on = [
    google_project_service.required,
    google_artifact_registry_repository.docker_repo,
    google_service_account.cloudrun_sa,
  ]

  lifecycle {
    ignore_changes = [
      client,
      client_version,
    ]

    precondition {
      condition = !local.secure_laptop_access || (
        trimspace(var.domain_name) != "" &&
        trimspace(var.iap_oauth_client_id) != "" &&
        trimspace(var.iap_oauth_client_secret) != "" &&
        trimspace(var.iap_user_email) != ""
      )
      error_message = "When enable_iap_laptop_access=true, set domain_name, iap_oauth_client_id, iap_oauth_client_secret, and iap_user_email."
    }
  }
}

resource "google_cloud_run_v2_service_iam_member" "public_access" {
  count = var.allow_unauthenticated && !local.secure_laptop_access ? 1 : 0

  location = google_cloud_run_v2_service.vllm_service.location
  name     = google_cloud_run_v2_service.vllm_service.name
  role     = "roles/run.invoker"
  member   = "allUsers"
}

resource "google_compute_region_network_endpoint_group" "vllm_neg" {
  count = local.iap_enabled ? 1 : 0

  name                  = "${local.full_service_name}-neg"
  project               = var.project_id
  region                = var.region
  network_endpoint_type = "SERVERLESS"

  cloud_run {
    service = google_cloud_run_v2_service.vllm_service.name
  }

  depends_on = [google_project_service.required]
}

resource "google_compute_security_policy" "laptop_only" {
  count = local.enable_ip_allowlist ? 1 : 0

  name    = "${local.full_service_name}-laptop-only"
  project = var.project_id

  rule {
    priority = 1000
    action   = "allow"
    match {
      versioned_expr = "SRC_IPS_V1"
      config {
        src_ip_ranges = [var.laptop_ipv4_cidr]
      }
    }
    description = "Allow laptop public IP"
  }

  rule {
    priority = 2147483647
    action   = "deny(403)"
    match {
      versioned_expr = "SRC_IPS_V1"
      config {
        src_ip_ranges = ["*"]
      }
    }
    description = "Deny all other IPs"
  }
}

resource "google_compute_backend_service" "vllm_backend" {
  count = local.iap_enabled ? 1 : 0

  name                  = "${local.full_service_name}-backend"
  project               = var.project_id
  protocol              = "HTTP"
  load_balancing_scheme = "EXTERNAL_MANAGED"
  security_policy       = local.enable_ip_allowlist ? google_compute_security_policy.laptop_only[0].id : null

  backend {
    group = google_compute_region_network_endpoint_group.vllm_neg[0].id
  }

  iap {
    enabled              = true
    oauth2_client_id     = var.iap_oauth_client_id
    oauth2_client_secret = var.iap_oauth_client_secret
  }

  depends_on = [google_project_service.required]
}

resource "google_compute_managed_ssl_certificate" "vllm_cert" {
  count = local.iap_enabled ? 1 : 0

  name    = "${local.full_service_name}-cert"
  project = var.project_id

  managed {
    domains = [var.domain_name]
  }
}

resource "google_compute_url_map" "vllm" {
  count = local.iap_enabled ? 1 : 0

  name            = "${local.full_service_name}-url-map"
  project         = var.project_id
  default_service = google_compute_backend_service.vllm_backend[0].id
}

resource "google_compute_target_https_proxy" "vllm" {
  count = local.iap_enabled ? 1 : 0

  name    = "${local.full_service_name}-https-proxy"
  project = var.project_id
  url_map = google_compute_url_map.vllm[0].id

  ssl_certificates = [google_compute_managed_ssl_certificate.vllm_cert[0].id]
}

resource "google_compute_global_address" "vllm" {
  count = local.iap_enabled ? 1 : 0

  name    = "${local.full_service_name}-ip"
  project = var.project_id
}

resource "google_compute_global_forwarding_rule" "vllm_https" {
  count = local.iap_enabled ? 1 : 0

  name                  = "${local.full_service_name}-https-fr"
  project               = var.project_id
  load_balancing_scheme = "EXTERNAL_MANAGED"
  ip_address            = google_compute_global_address.vllm[0].id
  port_range            = "443"
  target                = google_compute_target_https_proxy.vllm[0].id
}

resource "google_dns_record_set" "vllm_a_record" {
  count = local.create_dns_record ? 1 : 0

  name         = "${trimspace(var.domain_name)}."
  managed_zone = var.dns_managed_zone
  project      = var.project_id
  type         = "A"
  ttl          = 300
  rrdatas      = [google_compute_global_address.vllm[0].address]
}

resource "google_cloud_run_v2_service_iam_member" "iap_invoker" {
  count = local.iap_enabled ? 1 : 0

  project  = var.project_id
  location = google_cloud_run_v2_service.vllm_service.location
  name     = google_cloud_run_v2_service.vllm_service.name
  role     = "roles/run.invoker"
  member   = "serviceAccount:service-${data.google_project.current.number}@gcp-sa-iap.iam.gserviceaccount.com"

  depends_on = [google_project_service.required]
}

resource "google_iap_web_backend_service_iam_member" "iap_only_me" {
  count = local.iap_enabled ? 1 : 0

  project             = var.project_id
  web_backend_service = google_compute_backend_service.vllm_backend[0].name
  role                = "roles/iap.httpsResourceAccessor"
  member              = local.iap_member
}
