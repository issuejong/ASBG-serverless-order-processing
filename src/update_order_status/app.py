import os
from datetime import UTC, datetime

try:
    import boto3
except ImportError:
    boto3 = None


def _now() -> str:
    return datetime.now(UTC).isoformat()


def update_order_status(command: dict, orders_table) -> dict:
    order = dict(command["order"])
    status = command["status"]
    failure_reason = command.get("failureReason")

    expression_values = {
        ":status": status,
        ":updatedAt": _now(),
    }
    update_expression = "SET #status = :status, updatedAt = :updatedAt"
    if failure_reason:
        update_expression += ", failureReason = :failureReason"
        expression_values[":failureReason"] = failure_reason

    orders_table.update_item(
        Key={"orderId": order["orderId"]},
        UpdateExpression=update_expression,
        ExpressionAttributeNames={"#status": "status"},
        ExpressionAttributeValues=expression_values,
    )

    order["status"] = status
    order["updatedAt"] = expression_values[":updatedAt"]
    if failure_reason:
        order["failureReason"] = failure_reason
    return order


def lambda_handler(event, context):
    if boto3 is None:
        raise RuntimeError("boto3 is required in the AWS Lambda runtime.")
    orders_table = boto3.resource("dynamodb").Table(os.environ["ORDERS_TABLE_NAME"])
    return update_order_status(event, orders_table)
