terraform {
  required_version = "= 1.12.12"
  required_providers {
    dokploy    = { source = "vanillauys/dokploy", version = "= 1.12.0" }
    neon       = { source = "kislerdm/neon", version = "= 0.18.0" }
    vercel     = { source = "vercel/vercel", version = "= 5.9.1" }
    cloudflare = { source = "cloudflare/cloudflare", version = "= 5.9.0" }
    random     = { source = "hashicorp/random", version = "= 3.7.2" }
  }
  backend "s3" {}
  encryption {
    # The trusted CLI supplies the passphrase through TF_ENCRYPTION, never tfvars.
    key_provider "pbkdf2" "preview" {}
    method "aes_gcm" "preview" { keys = key_provider.pbkdf2.preview }
    state {
      method   = method.aes_gcm.preview
      enforced = true
    }
    plan {
      method   = method.aes_gcm.preview
      enforced = true
    }
  }
}

provider "dokploy" {}
provider "neon" {}
provider "vercel" {}
provider "cloudflare" {}
provider "random" {}
