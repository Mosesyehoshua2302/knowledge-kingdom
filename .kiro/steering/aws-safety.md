# AWS safety (all projects)

- Never run `terraform apply`, `cdk deploy`, `aws ... delete/terminate/put/update` or any deploy unless I ask for it in that message. Plan, diff, describe and list are fine.
- Use the least-privilege profile that works. Prefer read-only over admin. If unsure whether something is production, treat it as production and ask.
- Never read credential files (`~/.aws/credentials`, SSH keys). If `aws` has no credentials, ask me instead of retrying.
- If the AWS credentials file path is overridden for a project, use that project's setting rather than the default.
- Never print secret values, tokens or Terraform state contents.
- State claims about IAM, SCP or RCP behavior only when tested or taken from AWS docs, and say which.
