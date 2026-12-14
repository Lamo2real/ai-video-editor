#!/usr/bin/env bash
# Stores platform app keys in SSM Parameter Store (encrypted). Leave a value empty to keep it unchanged.
set -euo pipefail
REGION="${AWS_REGION:-eu-north-1}"
ask() {  # provider, field, label
  local value
  read -r -s -p "$3 (Enter to skip): " value; echo
  if [ -n "$value" ]; then
    aws ssm put-parameter --region "$REGION" --name "/cutline/oauth/$1/$2" --type SecureString \
      --value "$value" --overwrite > /dev/null && echo "  saved"
  fi
}
echo "YouTube (Google Cloud OAuth client)"; ask google client_id "Client ID"; ask google client_secret "Client secret"
echo "Instagram and Facebook (Meta app)";   ask meta client_id "App ID";      ask meta client_secret "App secret"
echo "TikTok";                              ask tiktok client_id "Client key"; ask tiktok client_secret "Client secret"
echo "Done. Open the app, Settings, and press Connect."
