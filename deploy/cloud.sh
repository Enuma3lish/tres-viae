#!/usr/bin/env bash
# Use the project-specific login. Never source .env or inherit the global gcloud account.
set -euo pipefail
cd "$(dirname "$0")/.."
project=tres-viae
region=asia-east1
job=tres-viae-evaluate
export CLOUDSDK_ACTIVE_CONFIG_NAME=tres-viae CLOUDSDK_CORE_DISABLE_PROMPTS=1
if [[ -x "$PWD/.venv/bin/python" ]]; then
  export CLOUDSDK_PYTHON="$PWD/.venv/bin/python"
fi
read_setting() { sed -n "s/^$1=//p" .env; }
account=$(read_setting TRES_VIAE_GCLOUD_ACCOUNT)
[[ -n "$account" && "$(read_setting TRES_VIAE_PROJECT_ID)" == "$project" ]] || {
  echo "Check TRES_VIAE_GCLOUD_ACCOUNT and TRES_VIAE_PROJECT_ID in .env." >&2
  exit 1
}
export CLOUDSDK_CORE_ACCOUNT="$account" CLOUDSDK_CORE_PROJECT="$project"
configured=$(gcloud config configurations describe tres-viae --format='value(properties.core.account,properties.core.project)')
if [[ "$configured" != "$account"$'\t'"$project" ]]; then
  echo "The tres-viae gcloud profile does not match .env. Stopping." >&2
  exit 1
fi

case "${1:-}" in
  proxy)
    exec gcloud run services proxy "$project" --region="$region" --port=18080
    ;;
  status)
    gcloud run services describe "$project" --region="$region" \
      --format='yaml(status.url,status.latestReadyRevisionName,status.traffic)'
    gcloud scheduler jobs describe tres-viae-daily --location="$region" \
      --format='yaml(state,schedule,timeZone,scheduleTime,lastAttemptTime,status)'
    gcloud run jobs executions list --job="$job" --region="$region" --limit=5 \
      --format='table(metadata.name,status.startTime,status.completionTime,status.succeededCount,status.failedCount)'
    exit 0
    ;;
  release) ;;
  *) echo "Usage: bash deploy/cloud.sh proxy|status|release" >&2; exit 2 ;;
esac

sheet=$(read_setting SPREADSHEET_ID)
model=$(read_setting GEMINI_MODEL)
version=$(read_setting GEMINI_SECRET_VERSION)
[[ "$sheet" =~ ^[a-zA-Z0-9_-]+$ && "$model" =~ ^gemini-[a-zA-Z0-9.-]+$ && "$version" =~ ^[1-9][0-9]*$ ]] || {
  echo "Invalid spreadsheet ID, model or numeric secret version." >&2
  exit 1
}
export PATH="$PWD/.tools/bin:$PATH"
uv run --locked --no-editable ruff check .
uv run --locked --no-editable ruff format --check .
uv run --locked --no-editable pytest -q
gcloud meta list-files-for-upload | .venv/bin/python -c '
import re, sys
for path in sys.stdin:
    if not re.fullmatch(r"(Dockerfile|\.dockerignore|README\.md|pyproject\.toml|uv\.lock|src/tres_viae/\w+\.py)", path.strip()):
        sys.exit("Unexpected build input: " + path)
    print(path.strip())
'
number=$(gcloud projects describe "$project" --format='value(projectNumber)')
bucket="gs://$project-$number-build"
repo="$region-docker.pkg.dev/$project/tres-viae/server"
domain="$project.iam.gserviceaccount.com"
build=$(gcloud builds submit . --config=deploy/cloudbuild.yaml --region="$region" \
  --substitutions="_IMAGE=$repo:$(date -u +%Y%m%d%H%M%S)" --gcs-source-staging-dir="$bucket/source" \
  --service-account="projects/$project/serviceAccounts/tres-viae-build@$domain" \
  --async --format='value(id)')
while true; do
  phase=$(gcloud builds describe "$build" --region="$region" --format='value(status)')
  case "$phase" in
    SUCCESS) break ;;
    WORKING|QUEUED|PENDING) sleep 10 ;;
    *) echo "Build $build failed ($phase)." >&2; exit 1 ;;
  esac
done
digest=$(gcloud builds describe "$build" --region="$region" --format='value(results.images[0].digest)')
[[ "$digest" =~ ^sha256:[0-9a-f]{64}$ ]]
image="$repo@$digest"
echo "Deploying $image"
gcloud run deploy "$project" --region="$region" --image="$image" \
  --service-account="tres-viae@$domain" --no-allow-unauthenticated --invoker-iam-check \
  --set-env-vars="SPREADSHEET_ID=$sheet,GEMINI_MODEL=$model" \
  --set-secrets="GEMINI_API_KEY=tres-viae-gemini:$version" \
  --min=0 --max=1 --min-instances=0 --max-instances=1 --cpu=1 --memory=1Gi \
  --cpu-throttling --no-cpu-boost --concurrency=1 --timeout=300s
gcloud run jobs deploy "$job" --region="$region" --image="$image" \
  --service-account="tres-viae-evaluator@$domain" --args=evaluate \
  --set-env-vars="SPREADSHEET_ID=$sheet,GEMINI_MODEL=$model" --clear-secrets --tasks=1 --parallelism=1 \
  --max-retries=1 --memory=1Gi --cpu=1 --task-timeout=300s
