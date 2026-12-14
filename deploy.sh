#!/bin/bash
set -e

NAMESPACE="uwe3eq"
RELEASE_NAME="webapp"
CHART_PATH="./helm/webapp"

if ! command -v helm &> /dev/null; then
    echo "Error: Helm is not installed!"
    exit 1
fi

echo "Deploying / upgrading release '$RELEASE_NAME' into namespace '$NAMESPACE'..."

helm upgrade --install "$RELEASE_NAME" "$CHART_PATH" \
    --namespace "$NAMESPACE" \
    --create-namespace

echo "--- Helm Release Status ---"
helm status "$RELEASE_NAME" -n "$NAMESPACE"
