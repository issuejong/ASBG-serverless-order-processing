import os

try:
    import boto3
except ImportError:
    boto3 = None


class InventoryNotEnough(Exception):
    pass


def _error_code(error: Exception) -> str | None:
    return getattr(error, "response", {}).get("Error", {}).get("Code")


def reserve_inventory(order: dict, products_table) -> dict:
    try:
        products_table.update_item(
            Key={"productId": order["productId"]},
            UpdateExpression="SET stock = stock - :quantity",
            ConditionExpression="attribute_exists(productId) AND stock >= :quantity",
            ExpressionAttributeValues={":quantity": order["quantity"]},
            ReturnValues="ALL_NEW",
        )
    except Exception as error:
        if _error_code(error) == "ConditionalCheckFailedException":
            raise InventoryNotEnough("재고가 부족하거나 상품이 존재하지 않습니다.") from error
        raise

    reserved_order = dict(order)
    reserved_order["inventoryReserved"] = True
    return reserved_order


def lambda_handler(event, context):
    if boto3 is None:
        raise RuntimeError("boto3 is required in the AWS Lambda runtime.")
    products_table = boto3.resource("dynamodb").Table(os.environ["PRODUCTS_TABLE_NAME"])
    return reserve_inventory(event, products_table)
