# shellcheck shell=bash

# Keep short-lived credentials in the calling step's shell.
aws_oidc_login() {
  local token credentials
  token=$(curl -fsS --retry 3 -H "Authorization: bearer ${ACTIONS_ID_TOKEN_REQUEST_TOKEN:?}" \
    "${ACTIONS_ID_TOKEN_REQUEST_URL:?}&audience=sts.amazonaws.com" | jq -er .value)
  printf '::add-mask::%s\n' "$token"
  credentials=$(aws sts assume-role-with-web-identity \
    --role-arn "${AWS_ROLE_ARN:?Set the GitHub environment role ARN}" \
    --role-session-name "verse-${GITHUB_JOB}-${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}" \
    --web-identity-token "$token" --duration-seconds 900 \
    --query 'Credentials.[AccessKeyId,SecretAccessKey,SessionToken]' --output text)
  read -r AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN <<< "$credentials"
  printf '::add-mask::%s\n' "$AWS_ACCESS_KEY_ID" "$AWS_SECRET_ACCESS_KEY" "$AWS_SESSION_TOKEN"
  export AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN
}
