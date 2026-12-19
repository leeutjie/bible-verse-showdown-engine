# Production deployment

CI runs Gitleaks against the fetched Git history and redacts findings. It builds the Linux x86-64 app image, checks its runtime permissions, and scans the image with Trivy. Fixable high and critical vulnerabilities and detected image secrets fail the image job. The job also starts the production Compose stack with a local TLS certificate to check ingress behavior. Keep scanner versions and published SHA-256 checksums paired when updating them.

## Host setup

Use a Linux x86-64 Lightsail instance with Docker Engine, Docker Compose v2.24.4 or later, AWS CLI v2, Bash, `curl`, `flock`, and `jq`. Point a public DNS name at the instance and allow inbound TCP 80 and 443. Caddy obtains and renews the certificate and redirects HTTP to HTTPS. Only Caddy publishes ports. Its certificate data persists in the `caddy-data` volume.

Install a root-owned checkout at `/opt/verse-showdown` for the SSM command. Update that checkout when changing the Compose files, the Caddyfile, or the deployment script. Keep `.env` readable only by the deployment operator. Use [the example configuration](../.env.example) for the PostgreSQL credentials, session secret, and optional provider settings. Add `VERSE_PUBLIC_HOST` with the bare public DNS name. The overlay derives the HTTPS origin and pins trust to Caddy's address on the dedicated `172.30.80.0/24` bridge. If the subnet overlaps with a host network, update both Caddy's address and `VERSE_TRUSTED_PROXY_IP` in [the production overlay](../compose.production.yaml).

The deployment script takes an ECR digest, pulls the image, runs migrations, brings up the app and Caddy, then checks `/api/v1/meta` over TLS. For a manual release or rollback, run the same script with the selected digest using a role that can pull that image. Check schema compatibility before rolling back an app version because migrations are applied before the switch.

```sh
bash deploy/deploy-image.sh '<account>.dkr.ecr.<region>.amazonaws.com/<repository>@sha256:<digest>'
```

## Enable AWS releases from GitHub Actions

1. Create a private ECR repository with immutable tags and register the Lightsail host as a Systems Manager hybrid managed node. Use SSM Agent 3.3.2746.0 or newer for environment-variable interpolation. Enable shared credentials for the agent's role so the root-run process can obtain an ECR login token. Grant that role `ecr:GetAuthorizationToken` and grant `ecr:BatchCheckLayerAvailability`, `ecr:BatchGetImage` and `ecr:GetDownloadUrlForLayer` on the release repository. [AWS hybrid node setup](https://docs.aws.amazon.com/systems-manager/latest/userguide/systems-manager-hybrid-multicloud.html) · [SSM Agent configuration](https://github.com/aws/amazon-ssm-agent#runtime-configuration)
2. Create the `VerseShowdownDeploy` SSM command document from [deploy/ssm-release.yaml](../deploy/ssm-release.yaml). It passes the image digest to the installed script using an environment variable. [AWS SSM document parameters](https://docs.aws.amazon.com/systems-manager/latest/userguide/documents-syntax-data-elements-parameters.html)
3. Configure the GitHub `release` and `production` environments to accept deployments from `main`. Create two AWS OIDC roles with `aud` equal to `sts.amazonaws.com` and `sub` equal to `repo:<owner>/<repo>:environment:release` or `repo:<owner>/<repo>:environment:production`, respectively. Set `AWS_REGION` in both environments or at repository level. [GitHub OIDC for AWS](https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-aws)
   - In `release`, set `AWS_PUBLISH_ROLE_ARN` and `ECR_REPOSITORY` (repository name). Grant the publish role `ecr:GetAuthorizationToken` on `*`. On the single ECR repository, grant `ecr:DescribeRepositories`, `ecr:DescribeImages`, `ecr:BatchCheckLayerAvailability`, `ecr:BatchGetImage`, `ecr:InitiateLayerUpload`, `ecr:UploadLayerPart`, `ecr:CompleteLayerUpload` and `ecr:PutImage`. [AWS permissions for pushing an image](https://docs.aws.amazon.com/AmazonECR/latest/userguide/image-push-iam.html)
   - In `production`, set `AWS_DEPLOY_ROLE_ARN` and `SSM_INSTANCE_ID` (the `mi-…` ID). Grant the deploy role `ssm:SendCommand` for the custom document and that managed node, and `ssm:GetCommandInvocation` on `*` for polling. [AWS Systems Manager IAM actions](https://docs.aws.amazon.com/service-authorization/latest/reference/list_awssystemsmanager.html)
4. Set the repository variable `AWS_RELEASE_ENABLED` to `true`. A push to `main` that passes all CI gates publishes the scanned image and passes the resulting ECR digest to the deployment job. The deploy job skips the release if `main` has already advanced. Its workflow summary records the image URI.
