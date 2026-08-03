#!/usr/bin/env bash
set -euo pipefail

STACK_NAME="${1:-serverless-order-demo-dev}"
PROFILE="${AWS_PROFILE:-asbg-root}"
REGION="${AWS_REGION:-ap-northeast-2}"

TABLE_NAME="$(aws cloudformation describe-stacks \
  --stack-name "$STACK_NAME" \
  --profile "$PROFILE" \
  --region "$REGION" \
  --query "Stacks[0].Outputs[?OutputKey=='ProductsTableName'].OutputValue | [0]" \
  --output text)"

if [[ -z "$TABLE_NAME" || "$TABLE_NAME" == "None" ]]; then
  echo "ProductsTableName 출력을 찾지 못했습니다. 배포된 스택 이름을 확인하세요." >&2
  exit 1
fi

aws dynamodb put-item \
  --table-name "$TABLE_NAME" \
  --profile "$PROFILE" \
  --region "$REGION" \
  --item '{"productId":{"S":"PRODUCT-1"},"name":{"S":"키보드"},"price":{"N":"15000"},"stock":{"N":"10"}}'

aws dynamodb put-item \
  --table-name "$TABLE_NAME" \
  --profile "$PROFILE" \
  --region "$REGION" \
  --item '{"productId":{"S":"PRODUCT-2"},"name":{"S":"마우스"},"price":{"N":"5000"},"stock":{"N":"20"}}'

echo "시연용 상품 데이터를 입력했습니다: $TABLE_NAME"
