import os
from datetime import UTC, datetime

try:
    import boto3
except ImportError:
    boto3 = None


class InventoryNotEnough(Exception):
    pass


def _error_code(error: Exception) -> str | None:
    return getattr(error, "response", {}).get("Error", {}).get("Code")


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _cancellation_reason(error: Exception, index: int) -> str | None:
    reasons = getattr(error, "response", {}).get("CancellationReasons", [])
    if len(reasons) <= index:
        return None
    return reasons[index].get("Code")


def reserve_inventory(
    order: dict,
    dynamodb_client,
    orders_table_name: str,
    products_table_name: str,
) -> dict:
    updated_at = _now()
    try:
        # Reserve the stock and record the reservation marker atomically. If
        # either update fails, DynamoDB rolls back both updates together.
        dynamodb_client.transact_write_items(
            TransactItems=[
                {
                    "Update": {
                        "TableName": products_table_name,
                        "Key": {"productId": {"S": order["productId"]}},
                        "UpdateExpression": "SET stock = stock - :quantity",
                        "ConditionExpression": "attribute_exists(productId) AND stock >= :quantity",
                        "ExpressionAttributeValues": {
                            ":quantity": {"N": str(order["quantity"])}
                        },
                    }
                },
                {
                    "Update": {
                        "TableName": orders_table_name,
                        "Key": {"orderId": {"S": order["orderId"]}},
                        "UpdateExpression": "SET inventoryReserved = :true, updatedAt = :updatedAt",
                        "ConditionExpression": "attribute_exists(orderId) AND attribute_not_exists(inventoryReserved)",
                        "ExpressionAttributeValues": {
                            ":true": {"BOOL": True},
                            ":updatedAt": {"S": updated_at},
                        },
                    }
                },
            ]
        )
    except Exception as error:
        if (
            _error_code(error) == "TransactionCanceledException"
            and _cancellation_reason(error, 0) == "ConditionalCheckFailed"
        ):
            raise InventoryNotEnough("재고가 부족하거나 상품이 존재하지 않습니다.") from error

        # A retried reservation must not subtract stock a second time. The
        # order condition fails after the first transaction has succeeded, so
        # it is safe to continue with the already-reserved order payload.
        if (
            _error_code(error) == "TransactionCanceledException"
            and _cancellation_reason(error, 1) == "ConditionalCheckFailed"
        ):
            reserved_order = dict(order)
            reserved_order["inventoryReserved"] = True
            return reserved_order
        raise

    reserved_order = dict(order)
    reserved_order["inventoryReserved"] = True
    reserved_order["updatedAt"] = updated_at
    return reserved_order


def lambda_handler(event, context):
    if boto3 is None:
        raise RuntimeError("boto3 is required in the AWS Lambda runtime.")
    dynamodb_client = boto3.client("dynamodb")
    return reserve_inventory(
        event,
        dynamodb_client,
        os.environ["ORDERS_TABLE_NAME"],
        os.environ["PRODUCTS_TABLE_NAME"],
    )
