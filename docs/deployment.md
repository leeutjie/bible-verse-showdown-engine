# Production deployment

The game runs at [scripture.louisbecker.dev](https://scripture.louisbecker.dev) on one Amazon Lightsail server with 1 GB of memory. The server, its address, DNS record, image registry and AWS roles are Terraform, in the private `lb-infra` repository under `stacks/prod/verse-showdown`. [Hosting decision](adr/ADR-0025.md)

## What happens on a push to main

1. **Checks.** CI runs the tests, Gitleaks over the Git history, and the image job. That job builds the Linux x86-64 image, checks its permissions, scans it with Trivy, and starts the production Compose stack behind Caddy with a local certificate. Fixable high and critical vulnerabilities fail it.
2. **Publish.** The `release` environment pushes the scanned image to the registry and passes on its digest.
3. **Deploy.** The `production` environment asks AWS Systems Manager to run the `VerseShowdownDeploy` document on the server with that digest. It skips the release if `main` has already moved on.
4. **On the server.** The document pulls the image and copies `/app/release` out of it to `/opt/verse-showdown`. Those are the Compose files, the Caddyfile and [deploy-image.sh](../deploy/deploy-image.sh). The script applies migrations, starts the new version and checks `/api/v1/meta` over HTTPS.

Publish and deploy run only while the repository variable `AWS_RELEASE_ENABLED` is `true`. Nothing connects to the server from outside, and GitHub holds no AWS keys.

When a scanner's version changes in the workflow, change its published SHA-256 with it.

## GitHub settings

| Where | Name | Value |
| --- | --- | --- |
| Repository **secret** | `AWS_ACCOUNT_ID` | The production account's 12-digit ID |
| Repository | `AWS_REGION` | `eu-west-1` |
| Repository | `AWS_RELEASE_ENABLED` | `true` |
| Environment `release` | `ECR_REPOSITORY` | `verse-showdown` |
| Environment `release` | `AWS_PUBLISH_ROLE_ARN` | The `publish_role_arn` output of the stack |
| Environment `production` | `AWS_DEPLOY_ROLE_ARN` | The `deploy_role_arn` output of the stack |
| Environment `production` | `SSM_INSTANCE_ID` | The server's `mi-` ID |

Everything else is a variable. The account ID is a secret only so that GitHub hides it in the workflow logs, which are public. Both environments accept deployments from `main` only.

## The server's settings

They are in `/opt/verse-showdown/.env`, readable by root. The server made its own database passwords and session secret on its first start, so leave those alone. To add single sign-on or ESV text, add these lines and deploy again:

```sh
VERSE_OIDC_ISSUER=https://accounts.google.com
VERSE_OIDC_CLIENT_ID=
VERSE_OIDC_CLIENT_SECRET=
VERSE_ESV_API_KEY=
VERSE_ESV_COPYRIGHT_NOTICE=""
```

The three OIDC settings go together, and so do the two for ESV. The app doesn't start with half of either. Register the exact callback `https://scripture.louisbecker.dev/api/auth/sso/callback` with the provider.

## Deploy again, or go back

Re-run the latest run on `main` from the Actions tab to deploy it again.

To go back, revert the change on `main`. Migrations are not undone, so first check that the older code can use the newer database. Postgres stays on its major version: a new one can't read the old one's data.

## When a deploy fails

The deploy job prints the command that shows what the server said. The version that was running stays up if the failure came before the switch. Docker's own logs are on the server: `sudo docker logs verse-showdown-app-1`.
