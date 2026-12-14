# Infrastructure

Region `eu-north-1`. The AI planner calls Bedrock in `eu-central-1` through the global Claude
inference profile (`var.bedrock_region`, `var.model_id`).

## One-time bootstrap (a human with admin access)

In a shell that has admin credentials for the target AWS account:

```sh
./scripts/bootstrap.sh
```

Then add to the GitHub repository (Settings, Secrets and variables, Actions):

- Variable `AWS_DEPLOY_ROLE_ARN`: printed by the script
- Variable `TF_STATE_BUCKET`: printed by the script
- Secret `ALLOWED_EMAILS` (optional): comma-separated emails that may create an account.
  Without it, only the very first account can be created (the owner); sign-up then closes.

The bootstrap state stays local (`infra/bootstrap/terraform.tfstate`, ignored by git). It only holds
the state bucket and the deploy role; if it is lost, import them again.

## Everything else

CI applies `infra/main` on every merge to `main`. Never apply it by hand.
Our resources are tagged `project=cutline`; resources tagged `terraform=true` belong to other teams
and are never touched.
