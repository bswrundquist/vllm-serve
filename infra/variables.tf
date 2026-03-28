variable "project_id" {
  description = "GCP project ID."
  type        = string
}

variable "region" {
  description = "GCP region for Cloud Run and Artifact Registry."
  type        = string
  default     = "us-central1"
}

variable "branch" {
  description = "Sanitized git branch name used in resource names."
  type        = string
  default     = "main"
}

variable "service_name" {
  description = "Base service name prefix."
  type        = string
  default     = "vllm"
}

variable "model_id" {
  description = "Model ID passed to vLLM (Hugging Face ID or local path)."
  type        = string
}

variable "image" {
  description = "Container image reference. If empty, defaults to latest tag in Artifact Registry."
  type        = string
  default     = ""
}

variable "accelerator_type" {
  description = "Cloud Run GPU accelerator type. Use 'none' for CPU-only deployments."
  type        = string
  default     = "nvidia-l4"
}

variable "gpu_count" {
  description = "Number of GPUs per instance when accelerator_type is not 'none'."
  type        = number
  default     = 1
}

variable "cpu" {
  description = "CPU limit for Cloud Run container."
  type        = string
  default     = "8"
}

variable "memory" {
  description = "Memory limit for Cloud Run container."
  type        = string
  default     = "32Gi"
}

variable "max_instances" {
  description = "Maximum Cloud Run instances."
  type        = number
  default     = 3
}

variable "min_instances" {
  description = "Minimum Cloud Run instances."
  type        = number
  default     = 0
}

variable "concurrency" {
  description = "Maximum concurrent requests per instance."
  type        = number
  default     = 10
}

variable "timeout_seconds" {
  description = "Request timeout in seconds."
  type        = number
  default     = 300
}

variable "ingress" {
  description = "Ingress mode: all, internal, or internal-and-cloud-load-balancing."
  type        = string
  default     = "internal-and-cloud-load-balancing"

  validation {
    condition = contains(
      [
        "all",
        "internal",
        "internal-and-cloud-load-balancing",
      ],
      var.ingress,
    )
    error_message = "ingress must be one of: all, internal, internal-and-cloud-load-balancing."
  }
}

variable "allow_unauthenticated" {
  description = "Whether to grant allUsers the run.invoker role."
  type        = bool
  default     = false
}

variable "enable_iap_laptop_access" {
  description = "Enable HTTPS Load Balancer + IAP front door for laptop-only authenticated access."
  type        = bool
  default     = false
}

variable "domain_name" {
  description = "Domain name for the HTTPS Load Balancer (required when enable_iap_laptop_access=true)."
  type        = string
  default     = ""
}

variable "iap_oauth_client_id" {
  description = "OAuth client ID used by IAP (required when enable_iap_laptop_access=true)."
  type        = string
  default     = ""
}

variable "iap_oauth_client_secret" {
  description = "OAuth client secret used by IAP (required when enable_iap_laptop_access=true)."
  type        = string
  default     = ""
  sensitive   = true
}

variable "iap_user_email" {
  description = "Google user email granted IAP access (required when enable_iap_laptop_access=true)."
  type        = string
  default     = ""
}

variable "laptop_ipv4_cidr" {
  description = "Optional IPv4 CIDR allowlist for Cloud Armor (example: 203.0.113.10/32)."
  type        = string
  default     = ""
}

variable "dns_managed_zone" {
  description = "Optional Cloud DNS managed zone name. When set, an A record for domain_name is created."
  type        = string
  default     = ""
}

variable "hf_token_secret_name" {
  description = "Secret Manager secret name containing Hugging Face token (optional)."
  type        = string
  default     = ""
}

variable "gcs_model_path" {
  description = "Optional GCS model path exposed to the container via GCS_MODEL_PATH."
  type        = string
  default     = ""
}

variable "tensor_parallel_size" {
  description = "vLLM tensor parallel size."
  type        = number
  default     = 1
}

variable "gpu_memory_utilization" {
  description = "vLLM GPU memory utilization fraction."
  type        = number
  default     = 0.90
}

variable "max_model_len" {
  description = "Optional max model length passed to vLLM."
  type        = string
  default     = ""
}

variable "dtype" {
  description = "vLLM dtype (auto, float16, bfloat16)."
  type        = string
  default     = "auto"
}

variable "quantization" {
  description = "Optional quantization method (awq, gptq, ...)."
  type        = string
  default     = ""
}

variable "trust_remote_code" {
  description = "Whether to trust remote model code."
  type        = bool
  default     = false
}

variable "enable_prefix_caching" {
  description = "Enable vLLM prefix caching."
  type        = bool
  default     = true
}

variable "max_num_batched_tokens" {
  description = "Optional max number of batched tokens for vLLM."
  type        = string
  default     = ""
}
