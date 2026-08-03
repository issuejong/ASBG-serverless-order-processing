import os
from datetime import UTC, datetime

try:
    import boto3
except ImportError:
    boto3 = None


class PaymentTemporaryError(Exception):
    pass


class PaymentPermanentError(Exception):
    pass


def _now() -> str:
    return datetime.now(UTC).isoformat()


def process_payment(order: dict, orders_table) -> dict:
    result = orders_table.update_item(
        Key={"orderId": order["orderId"]},
        UpdateExpression="ADD paymentAttempts :one SET updatedAt = :updatedAt",
        ExpressionAttributeValues={":one": 1, ":updatedAt": _now()},
        ReturnValues="UPDATED_NEW",
    )
    attempts = int(result.get("Attributes", {}).get("paymentAttempts", 1))
    scenario = order.get("paymentScenario", "SUCCESS")

    if scenario == "RETRY_THEN_SUCCESS" and attempts < 3:
        raise PaymentTemporaryError(f"일시적인 결제 오류입니다. 현재 시도 횟수: {attempts}")
    if scenario == "FAIL":
        raise PaymentPermanentError("가상 결제가 거절되었습니다.")

    paid_order = dict(order)
    paid_order["paymentStatus"] = "APPROVED"
    paid_order["paymentId"] = f"PAY-{order['orderId'].replace('ORDER-', '')}"
    paid_order["paymentAttempts"] = attempts
    return paid_order


def lambda_handler(event, context):
    if boto3 is None:
        raise RuntimeError("boto3 is required in the AWS Lambda runtime.")
    orders_table = boto3.resource("dynamodb").Table(os.environ["ORDERS_TABLE_NAME"])
    return process_payment(event, orders_table)
