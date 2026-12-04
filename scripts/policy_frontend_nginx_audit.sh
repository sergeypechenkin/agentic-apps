#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat <<'USAGE'
Usage:
  policy_frontend_nginx_audit.sh --resource-group <rg> --app <container-app-name> [--dockerfile <path>]

Purpose:
  Inventory the deployed Policy Q&A frontend revision/image details and inspect live NGINX
  version/build/configuration for HTTP/2 listener exposure.

Notes:
  - Requires Azure CLI login with access to the target Container App and (optionally) ACR.
  - This script prints operational evidence to stdout; do not post raw output in public issues.
USAGE
}

RESOURCE_GROUP=""
APP_NAME=""
DOCKERFILE_PATH="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)/src/frontend/Dockerfile"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --resource-group)
      RESOURCE_GROUP="${2:-}"
      shift 2
      ;;
    --app)
      APP_NAME="${2:-}"
      shift 2
      ;;
    --dockerfile)
      DOCKERFILE_PATH="${2:-}"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown argument: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if [[ -z "$RESOURCE_GROUP" || -z "$APP_NAME" ]]; then
  usage >&2
  exit 2
fi

if ! az account show >/dev/null 2>&1; then
  echo "Azure CLI is not logged in. Run: az login" >&2
  exit 1
fi

echo "=== Source image reference (repository) ==="
if [[ -f "$DOCKERFILE_PATH" ]]; then
  grep -nE '^FROM nginx:' "$DOCKERFILE_PATH" || true
else
  echo "Dockerfile not found: $DOCKERFILE_PATH" >&2
fi

echo
echo "=== Deployed revisions (Container App) ==="
az containerapp revision list \
  --resource-group "$RESOURCE_GROUP" \
  --name "$APP_NAME" \
  --query "[].{revision:name,active:properties.active,trafficWeight:properties.trafficWeight,image:properties.template.containers[0].image}" \
  -o table

ACTIVE_REVISIONS="$(az containerapp revision list \
  --resource-group "$RESOURCE_GROUP" \
  --name "$APP_NAME" \
  --query "[?properties.active].name" \
  -o tsv)"

if [[ -z "$ACTIVE_REVISIONS" ]]; then
  echo "No active revisions found for $APP_NAME" >&2
  exit 1
fi

ingress_transport="$(az containerapp show \
  --resource-group "$RESOURCE_GROUP" \
  --name "$APP_NAME" \
  --query "properties.configuration.ingress.transport" \
  -o tsv)"

ingress_target_port="$(az containerapp show \
  --resource-group "$RESOURCE_GROUP" \
  --name "$APP_NAME" \
  --query "properties.configuration.ingress.targetPort" \
  -o tsv)"

echo "Ingress transport: ${ingress_transport:-unknown}"
echo "Ingress targetPort: ${ingress_target_port:-unknown}"

echo
echo "=== Ingress traffic assignments (latestRevision targets latestRevisionName) ==="
az containerapp show \
  --resource-group "$RESOURCE_GROUP" \
  --name "$APP_NAME" \
  --query "{latestRevisionName:properties.latestRevisionName,traffic:properties.configuration.ingress.traffic}" \
  -o json

# Keep the revision list separate from stdin used by az containerapp exec.
while IFS= read -r -u 3 ACTIVE_REVISION; do
  echo
  echo "=== Active revision: $ACTIVE_REVISION ==="

  ACTIVE_IMAGE="$(az containerapp revision show \
    --resource-group "$RESOURCE_GROUP" \
    --name "$APP_NAME" \
    --revision "$ACTIVE_REVISION" \
    --query "properties.template.containers[0].image" \
    -o tsv)"

  echo "Active image reference: $ACTIVE_IMAGE"

  echo
  echo "=== Image digest provenance attempt ==="
  if [[ "$ACTIVE_IMAGE" == *"@sha256:"* ]]; then
    echo "Image is already digest-pinned in the active revision: $ACTIVE_IMAGE"
  else
    echo "Active revision image is tag-based (not digest-pinned in revision payload)."
    registry="${ACTIVE_IMAGE%%/*}"
    remainder="${ACTIVE_IMAGE#*/}"
    repository="${remainder%:*}"
    tag="${remainder##*:}"
    if [[ "$registry" == *.azurecr.io && "$tag" != "$remainder" ]]; then
      acr_name="${registry%%.azurecr.io}"
      digest="$(az acr repository show-manifests \
        --name "$acr_name" \
        --repository "$repository" \
        --query "[?contains(tags, '$tag')].digest | [0]" \
        -o tsv 2>/dev/null || true)"
      if [[ -n "$digest" ]]; then
        echo "Current ACR tag digest for ${repository}:${tag}: ${digest} (registry lookup only; running image digest remains unverified)"
      else
        echo "Could not resolve digest in ACR for ${repository}:${tag}. Check ACR permissions or image retention."
      fi
    else
      echo "Non-ACR image or untagged format; resolve digest from the image registry separately."
    fi
  fi

  echo
  echo "=== Live NGINX version/build/modules ==="
  az containerapp exec \
    --resource-group "$RESOURCE_GROUP" \
    --name "$APP_NAME" \
    --revision "$ACTIVE_REVISION" \
    --command "sh -lc 'nginx -v 2>&1; echo; nginx -V 2>&1'"

  echo
  echo "=== Live effective NGINX listeners (http2 evidence) ==="
  az containerapp exec \
    --resource-group "$RESOURCE_GROUP" \
    --name "$APP_NAME" \
    --revision "$ACTIVE_REVISION" \
    --command "sh -lc 'config=\$(nginx -T 2>&1) || { printf \"%s\\n\" \"\$config\" >&2; exit 1; }; printf \"%s\\n\" \"\$config\" | grep -nE \"^[[:space:]]*listen|http2\" || true'"
done 3<<< "$ACTIVE_REVISIONS"

echo
echo "=== Expected interpretation ==="
echo "- CVE-2026-123007 and CVE-2026-123633 require HTTP/2 at an NGINX listener."
echo "- Edge HTTP/2 negotiation alone is not sufficient if NGINX listeners are HTTP/1.x only."
