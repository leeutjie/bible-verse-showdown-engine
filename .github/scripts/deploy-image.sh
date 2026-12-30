#!/usr/bin/env bash
set -euo pipefail

: "${AWS_REGION:?Set AWS_REGION}" "${SSM_INSTANCE_ID:?Set SSM_INSTANCE_ID}" "${VERSE_RELEASE:?Missing release}"
: "${AWS_ACCOUNT_ID:?Set the AWS_ACCOUNT_ID secret}"
head=$(gh api "repos/$GITHUB_REPOSITORY/git/ref/heads/main" --jq .object.sha)
if [[ $head != "$GITHUB_SHA" ]]; then
  printf 'Skipped deployment because `main` has advanced past `%s`.\n' "$GITHUB_SHA" >> "$GITHUB_STEP_SUMMARY"
  exit 0
fi

image="$AWS_ACCOUNT_ID.dkr.ecr.$AWS_REGION.amazonaws.com/$VERSE_RELEASE"
parameters=$(jq -cn --arg image "$image" '{Image: [$image]}')
source .github/scripts/aws-oidc.sh
aws_oidc_login
command_id=$(aws ssm send-command --document-name VerseShowdownDeploy \
  --instance-ids "$SSM_INSTANCE_ID" --parameters "$parameters" --timeout-seconds 120 \
  --query Command.CommandId --output text)
for ((poll = 0; poll < 65; poll++)); do
  if ! status=$(aws ssm get-command-invocation --command-id "$command_id" \
    --instance-id "$SSM_INSTANCE_ID" --query Status --output text 2>&1); then
    [[ $status == *InvocationDoesNotExist* ]] || { printf '%s\n' "$status" >&2; exit 1; }
    status=Pending
  fi
  case "$status" in
    Success)
      printf 'Deployed `%s`\n' "$VERSE_RELEASE" >> "$GITHUB_STEP_SUMMARY"
      exit 0
      ;;
    Pending|InProgress|Delayed|Cancelling) sleep 10 ;;
    *)
      printf 'SSM command %s ended with status %s. To read what the server said:\n' "$command_id" "$status" >&2
      printf '  aws ssm get-command-invocation --profile prod-ro --region %s --instance-id %s --command-id %s --query "[StandardOutputContent,StandardErrorContent]" --output text\n' \
        "$AWS_REGION" "$SSM_INSTANCE_ID" "$command_id" >&2
      exit 1
      ;;
  esac
done
printf 'Timed out waiting for SSM command %s.\n' "$command_id" >&2
exit 1
