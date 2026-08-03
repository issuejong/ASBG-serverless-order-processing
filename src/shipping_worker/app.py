import json
import os
from datetime import UTC, datetime

try:
    import boto3
except ImportError:
    boto3 = None


class ShippingProcessingError(Exception):
    pass


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _error_code(error: Exception) -> str | None:
    return getattr(error, "response", {}).get("Error", {}).get("Code")


def request_shipping(detail: dict, orders_table) -> None:
    if detail.get("shippingScenario", "SUCCESS") == "FAIL":
        raise ShippingProcessingError("발표용 배송 처리 실패가 요청되었습니다.")

    try:
        orders_table.update_item(
            Key={"orderId": detail["orderId"]},
            UpdateExpression="SET shippingStatus = :status, shippingRequestedAt = :requestedAt",
            ConditionExpression="attribute_not_exists(shippingStatus) OR shippingStatus = :pending",
            ExpressionAttributeValues={
                ":status": "REQUESTED",
                ":pending": "PENDING",
                ":requestedAt": _now(),
            },
        )
    except Exception as error:
        # Re-delivery of a successfully processed SQS message is safe to ignore.
        if _error_code(error) != "ConditionalCheckFailedException":
            raise


def lambda_handler(event, context):
    if boto3 is None:
        raise RuntimeError("boto3 is required in the AWS Lambda runtime.")
    orders_table = boto3.resource("dynamodb").Table(os.environ["ORDERS_TABLE_NAME"])
    for record in event.get("Records", []):
        envelope = json.loads(record["body"])
        detail = envelope.get("detail", envelope)
        request_shipping(detail, orders_table)
    return {"processedRecords": len(event.get("Records", []))}
