#!/usr/bin/env bash
set -euo pipefail

API_URL="${1:?사용법: ./scripts/demo-shipping-dlq.sh <API_URL>}"
curl --fail-with-body --silent --show-error \
  --request POST "${API_URL%/}/orders" \
  --header "content-type: application/json" \
  --data @events/order-shipping-failure.json
echo
