import os

try:
    import boto3
except ImportError:
    boto3 = None


class ValidationError(Exception):
    pass


def validate_order(order: dict, products_table) -> dict:
    for field in ("orderId", "customerId", "productId", "quantity"):
        if not order.get(field):
            raise ValidationError(f"{field} 값이 없습니다.")

    quantity = order["quantity"]
    if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity < 1:
        raise ValidationError("quantity는 1 이상의 정수여야 합니다.")

    product = products_table.get_item(Key={"productId": order["productId"]}).get("Item")
    if product is None:
        raise ValidationError("존재하지 않는 상품입니다.")
    if "price" not in product:
        raise ValidationError("상품 가격 정보가 없습니다.")

    validated_order = dict(order)
    validated_order["unitPrice"] = product["price"]
    validated_order["totalPrice"] = product["price"] * quantity
    validated_order["validated"] = True
    return validated_order


def lambda_handler(event, context):
    if boto3 is None:
        raise RuntimeError("boto3 is required in the AWS Lambda runtime.")
    products_table = boto3.resource("dynamodb").Table(os.environ["PRODUCTS_TABLE_NAME"])
    return validate_order(event, products_table)
