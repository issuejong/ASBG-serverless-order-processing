import os
from datetime import UTC, datetime

try:
    import boto3
except ImportError:
    boto3 = None


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _error_code(error: Exception) -> str | None:
    return getattr(error, "response", {}).get("Error", {}).get("Code")


def _is_duplicate_compensation(error: Exception) -> bool:
    reasons = getattr(error, "response", {}).get("CancellationReasons", [])
    # The order update is the second transaction item. Its conditional failure
    # means another execution already completed the inventory rollback.
    return len(reasons) >= 2 and reasons[1].get("Code") == "ConditionalCheckFailed"


def release_inventory(order: dict, dynamodb_client, orders_table_name: str, products_table_name: str) -> dict:
    if not order.get("inventoryReserved"):
        return dict(order)

    try:
        dynamodb_client.transact_write_items(
            TransactItems=[
                {
                    "Update": {
                        "TableName": products_table_name,
                        "Key": {"productId": {"S": order["productId"]}},
                        "UpdateExpression": "SET stock = stock + :quantity",
                        "ExpressionAttributeValues": {
                            ":quantity": {"N": str(order["quantity"])}
                        },
                    }
                },
                {
                    "Update": {
                        "TableName": orders_table_name,
                        "Key": {"orderId": {"S": order["orderId"]}},
                        "UpdateExpression": "SET inventoryReserved = :false, inventoryReleased = :true, updatedAt = :updatedAt",
                        "ConditionExpression": "inventoryReserved = :true AND attribute_not_exists(inventoryReleased)",
                        "ExpressionAttributeValues": {
                            ":false": {"BOOL": False},
                            ":true": {"BOOL": True},
                            ":updatedAt": {"S": _now()},
                        },
                    }
                },
            ]
        )
    except Exception as error:
        # A duplicated compensation call means the original rollback already succeeded.
        if _error_code(error) != "TransactionCanceledException" or not _is_duplicate_compensation(error):
            raise

    released_order = dict(order)
    released_order["inventoryReserved"] = False
    released_order["inventoryReleased"] = True
    return released_order


def lambda_handler(event, context):
    if boto3 is None:
        raise RuntimeError("boto3 is required in the AWS Lambda runtime.")
    dynamodb_client = boto3.client("dynamodb")
    return release_inventory(
        event,
        dynamodb_client,
        os.environ["ORDERS_TABLE_NAME"],
        os.environ["PRODUCTS_TABLE_NAME"],
    )
