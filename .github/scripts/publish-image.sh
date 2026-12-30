#!/usr/bin/env bash
set -euo pipefail

: "${AWS_REGION:?Set AWS_REGION}" "${ECR_REPOSITORY:?Set ECR_REPOSITORY}"
: "${AWS_ACCOUNT_ID:?Set the AWS_ACCOUNT_ID secret}"
docker load --input "$RUNNER_TEMP/scanned-image/verse-image.tar.gz"

source .github/scripts/aws-oidc.sh
aws_oidc_login
repository=$(aws ecr describe-repositories --repository-names "$ECR_REPOSITORY" \
  --query 'repositories[0].repositoryUri' --output text)
tag="${GITHUB_SHA}-${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}"
docker_config=$(mktemp -d)
trap 'rm -r -- "$docker_config"' EXIT
aws ecr get-login-password | docker --config "$docker_config" login \
  --username AWS --password-stdin "${repository%%/*}"
docker tag verse-showdown:ci "$repository:$tag"
docker --config "$docker_config" push "$repository:$tag"
digest=$(aws ecr describe-images --repository-name "$ECR_REPOSITORY" \
  --image-ids "imageTag=$tag" --query 'imageDetails[0].imageDigest' --output text)
[[ $digest =~ ^sha256:[0-9a-f]{64}$ ]]
# Without the registry's address: that holds the account ID, and GitHub drops an output with a
# secret in it.
printf 'release=%s@%s\n' "$ECR_REPOSITORY" "$digest" >> "$GITHUB_OUTPUT"
printf 'Published `%s@%s`\n' "$ECR_REPOSITORY" "$digest" >> "$GITHUB_STEP_SUMMARY"
