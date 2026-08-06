#!/usr/bin/env bash
# Deploy admin-portal/ to Amplify (demo branch) with cache-busted assets.
# Every local ?v=... becomes a unique build stamp so browsers can never
# serve stale JS/CSS after a deploy.
#
# Usage: scripts/deploy_portal.sh
set -euo pipefail

APP_ID="dw5eoj619arom"
BRANCH="demo"
REGION="eu-west-1"

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BUILD="$(date +%Y%m%d%H%M%S)"
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT

cp -R "$ROOT/admin-portal/." "$STAGE/"
find "$STAGE" -name '.DS_Store' -delete
# Stamp every local asset version with this build id
find "$STAGE" -name '*.html' -exec sed -i '' -E "s/\?v=[A-Za-z0-9.\-]+/?v=$BUILD/g" {} \;

ZIP="$STAGE/portal.zip"
(cd "$STAGE" && zip -q -r portal.zip . -x portal.zip)

DEPLOY_JSON="$(aws amplify create-deployment --region "$REGION" --app-id "$APP_ID" --branch-name "$BRANCH" --output json)"
JOB_ID="$(echo "$DEPLOY_JSON" | python3 -c 'import json,sys; print(json.load(sys.stdin)["jobId"])')"
UPLOAD_URL="$(echo "$DEPLOY_JSON" | python3 -c 'import json,sys; print(json.load(sys.stdin)["zipUploadUrl"])')"

curl -s -T "$ZIP" "$UPLOAD_URL"
aws amplify start-deployment --region "$REGION" --app-id "$APP_ID" --branch-name "$BRANCH" --job-id "$JOB_ID" >/dev/null

echo "build $BUILD deploying (job $JOB_ID)..."
while true; do
    STATUS="$(aws amplify get-job --region "$REGION" --app-id "$APP_ID" --branch-name "$BRANCH" --job-id "$JOB_ID" --query 'job.summary.status' --output text)"
    [ "$STATUS" = "SUCCEED" ] && break
    [ "$STATUS" = "FAILED" ] && { echo "DEPLOY FAILED"; exit 1; }
    sleep 3
done
echo "live: https://argus.customapp.co.za (build $BUILD)"
