#!/usr/bin/env bash
set -euo pipefail

API_URL="${1:?사용법: ./scripts/demo-payment-failure.sh <API_URL>}"
curl --fail-with-body --silent --show-error \
  --request POST "${API_URL%/}/orders" \
  --header "content-type: application/json" \
  --data @events/order-payment-failure.json
echo
