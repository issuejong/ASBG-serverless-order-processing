import json
import os
import uuid
from datetime import UTC, datetime
from decimal import Decimal

try:
    import boto3
except ImportError:  # Allows unit tests to run without AWS libraries installed locally.
    boto3 = None


ALLOWED_PAYMENT_SCENARIOS = {"SUCCESS", "RETRY_THEN_SUCCESS", "FAIL"}
ALLOWED_SHIPPING_SCENARIOS = {"SUCCESS", "FAIL"}


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _json_default(value):
    if isinstance(value, Decimal):
        return int(value) if value % 1 == 0 else float(value)
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def _response(status_code: int, body: dict) -> dict:
    return {
        "statusCode": status_code,
        "headers": {
            "content-type": "application/json; charset=utf-8",
            "access-control-allow-origin": "*",
        },
        "body": json.dumps(body, default=_json_default),
    }


def _parse_request_body(event: dict) -> dict:
    body = event.get("body")
    if isinstance(body, str):
        try:
            return json.loads(body)
        except json.JSONDecodeError as error:
            raise ValueError("요청 본문은 올바른 JSON이어야 합니다.") from error
    if isinstance(body, dict):
        return body
    raise ValueError("요청 본문이 필요합니다.")


def _validate_request(payload: dict) -> None:
    for field in ("customerId", "productId", "quantity"):
        if field not in payload:
            raise ValueError(f"{field} 값이 필요합니다.")

    if not isinstance(payload["customerId"], str) or not payload["customerId"].strip():
        raise ValueError("customerId는 비어 있지 않은 문자열이어야 합니다.")
    if not isinstance(payload["productId"], str) or not payload["productId"].strip():
        raise ValueError("productId는 비어 있지 않은 문자열이어야 합니다.")
    if isinstance(payload["quantity"], bool) or not isinstance(payload["quantity"], int) or payload["quantity"] < 1:
        raise ValueError("quantity는 1 이상의 정수여야 합니다.")

    if payload.get("paymentScenario", "SUCCESS") not in ALLOWED_PAYMENT_SCENARIOS:
        raise ValueError("paymentScenario는 SUCCESS, RETRY_THEN_SUCCESS, FAIL 중 하나여야 합니다.")
    if payload.get("shippingScenario", "SUCCESS") not in ALLOWED_SHIPPING_SCENARIOS:
        raise ValueError("shippingScenario는 SUCCESS, FAIL 중 하나여야 합니다.")


def create_order(payload: dict, orders_table, workflow_client) -> dict:
    _validate_request(payload)
    created_at = _now()
    order = {
        "orderId": f"ORDER-{uuid.uuid4().hex[:12].upper()}",
        "customerId": payload["customerId"].strip(),
        "productId": payload["productId"].strip(),
        "quantity": payload["quantity"],
        "paymentScenario": payload.get("paymentScenario", "SUCCESS"),
        "shippingScenario": payload.get("shippingScenario", "SUCCESS"),
        "status": "PENDING",
        "createdAt": created_at,
        "updatedAt": created_at,
    }
    orders_table.put_item(
        Item=order,
        ConditionExpression="attribute_not_exists(orderId)",
    )

    try:
        execution = workflow_client.start_execution(
            stateMachineArn=os.environ["ORDER_WORKFLOW_ARN"],
            name=order["orderId"],
            input=json.dumps(order),
        )
    except Exception:
        orders_table.update_item(
            Key={"orderId": order["orderId"]},
            UpdateExpression="SET #status = :status, updatedAt = :updatedAt",
            ExpressionAttributeNames={"#status": "status"},
            ExpressionAttributeValues={
                ":status": "START_FAILED",
                ":updatedAt": _now(),
            },
        )
        raise

    orders_table.update_item(
        Key={"orderId": order["orderId"]},
        UpdateExpression="SET #status = :status, executionArn = :executionArn, updatedAt = :updatedAt",
        ExpressionAttributeNames={"#status": "status"},
        ExpressionAttributeValues={
            ":status": "PROCESSING",
            ":executionArn": execution["executionArn"],
            ":updatedAt": _now(),
        },
    )
    order["status"] = "PROCESSING"
    order["executionArn"] = execution["executionArn"]
    return order


def get_order(order_id: str, orders_table) -> dict | None:
    result = orders_table.get_item(Key={"orderId": order_id})
    return result.get("Item")


def lambda_handler(event, context):
    if boto3 is None:
        raise RuntimeError("boto3 is required in the AWS Lambda runtime.")

    request_context = event.get("requestContext", {})
    http = request_context.get("http", {})
    method = http.get("method") or event.get("httpMethod")
    orders_table = boto3.resource("dynamodb").Table(os.environ["ORDERS_TABLE_NAME"])

    try:
        if method == "POST":
            workflow_client = boto3.client("stepfunctions")
            order = create_order(_parse_request_body(event), orders_table, workflow_client)
            return _response(202, order)

        if method == "GET":
            order_id = event.get("pathParameters", {}).get("orderId")
            if not order_id:
                return _response(400, {"message": "orderId가 필요합니다."})
            order = get_order(order_id, orders_table)
            if order is None:
                return _response(404, {"message": "주문을 찾을 수 없습니다."})
            return _response(200, order)

        return _response(405, {"message": "지원하지 않는 HTTP 메서드입니다."})
    except ValueError as error:
        return _response(400, {"message": str(error)})
    except Exception as error:
        print(json.dumps({"level": "ERROR", "message": str(error)}))
        return _response(500, {"message": "주문 처리 시작 중 오류가 발생했습니다."})
