#!/usr/bin/env bash
# One-time AWS setup for CI/CD. Run in a shell that already has admin credentials for the target
# account (for example after `assume_role bf-awsopslab-admin`). Safe to re-run.
set -euo pipefail
cd "$(dirname "$0")/../infra/bootstrap"
aws sts get-caller-identity --query Arn --output text | sed -E 's/[0-9]{12}/XXXXXXXXXXXX/'
CREATE=true
if aws iam list-open-id-connect-providers --query 'OpenIDConnectProviderList[].Arn' --output text \
   | grep -q token.actions.githubusercontent.com; then
  CREATE=false
  echo "GitHub OIDC provider already exists in this account; reusing it."
fi
terraform init -input=false
terraform apply -input=false ${AUTO_APPROVE:+-auto-approve} -var "create_oidc_provider=$CREATE"
echo
echo "Done. Values for GitHub (repository variables):"
echo "  AWS_DEPLOY_ROLE_ARN=$(terraform output -raw deploy_role_arn | sed -E 's/[0-9]{12}/ACCOUNT/')"
echo "  TF_STATE_BUCKET=$(terraform output -raw state_bucket | sed -E 's/[0-9]{12}/ACCOUNT/')"
terraform output -json > /tmp/cutline-bootstrap.json
echo "Full values saved to /tmp/cutline-bootstrap.json"
