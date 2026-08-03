import importlib.util
import json
import os
import sys
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def load_handler(folder: str):
    module_name = f"test_{folder}_app"
    app_path = PROJECT_ROOT / "src" / folder / "app.py"
    spec = importlib.util.spec_from_file_location(module_name, app_path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


orders_api = load_handler("orders_api")
validate_order = load_handler("validate_order")
reserve_inventory = load_handler("reserve_inventory")
process_payment = load_handler("process_payment")
release_inventory = load_handler("release_inventory")
update_order_status = load_handler("update_order_status")
shipping_worker = load_handler("shipping_worker")


class FakeClientError(Exception):
    def __init__(self, code):
        self.response = {"Error": {"Code": code}}


class FakeTransactionCanceledError(Exception):
    def __init__(self, reasons):
        self.response = {
            "Error": {"Code": "TransactionCanceledException"},
            "CancellationReasons": [{"Code": reason} for reason in reasons],
        }


class FakeProductsTable:
    def __init__(self, product=None, stock=10, fail_condition=False):
        self.product = product or {"productId": "PRODUCT-1", "price": 15000, "stock": stock}
        self.stock = stock
        self.fail_condition = fail_condition

    def get_item(self, **kwargs):
        if kwargs["Key"]["productId"] != self.product["productId"]:
            return {}
        return {"Item": self.product}

    def update_item(self, **kwargs):
        if self.fail_condition or self.stock < kwargs["ExpressionAttributeValues"][":quantity"]:
            raise FakeClientError("ConditionalCheckFailedException")
        self.stock -= kwargs["ExpressionAttributeValues"][":quantity"]
        return {"Attributes": {"stock": self.stock}}


class FakePaymentOrdersTable:
    def __init__(self):
        self.attempts = 0

    def update_item(self, **kwargs):
        self.attempts += 1
        return {"Attributes": {"paymentAttempts": self.attempts}}


class FakeOrdersTable:
    def __init__(self):
        self.items = {}
        self.update_calls = []

    def put_item(self, **kwargs):
        item = kwargs["Item"]
        self.items[item["orderId"]] = dict(item)

    def get_item(self, **kwargs):
        item = self.items.get(kwargs["Key"]["orderId"])
        return {"Item": item} if item else {}

    def update_item(self, **kwargs):
        self.update_calls.append(kwargs)
        return {}


class FakeWorkflowClient:
    def start_execution(self, **kwargs):
        return {"executionArn": f"arn:aws:states:demo:execution:{kwargs['name']}"}


class FakeDynamoClient:
    def __init__(self, error=None):
        self.calls = []
        self.error = error

    def transact_write_items(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error


class TestOrderHandlers(unittest.TestCase):
    def setUp(self):
        self.order = {
            "orderId": "ORDER-1001",
            "customerId": "USER-10",
            "productId": "PRODUCT-1",
            "quantity": 2,
            "paymentScenario": "SUCCESS",
            "shippingScenario": "SUCCESS",
        }

    def test_validate_order_adds_price_and_total(self):
        result = validate_order.validate_order(self.order, FakeProductsTable())
        self.assertEqual(result["unitPrice"], 15000)
        self.assertEqual(result["totalPrice"], 30000)
        self.assertTrue(result["validated"])

    def test_reserve_inventory_uses_one_transaction_and_persists_reservation(self):
        client = FakeDynamoClient()
        result = reserve_inventory.reserve_inventory(self.order, client, "orders", "products")
        self.assertTrue(result["inventoryReserved"])
        self.assertEqual(len(client.calls), 1)
        self.assertEqual(len(client.calls[0]["TransactItems"]), 2)
        self.assertEqual(
            client.calls[0]["TransactItems"][0]["Update"]["TableName"],
            "products",
        )
        self.assertEqual(
            client.calls[0]["TransactItems"][1]["Update"]["TableName"],
            "orders",
        )

    def test_reserve_inventory_raises_when_stock_is_insufficient(self):
        client = FakeDynamoClient(
            error=FakeTransactionCanceledError(["ConditionalCheckFailed", "None"])
        )
        with self.assertRaises(reserve_inventory.InventoryNotEnough):
            reserve_inventory.reserve_inventory(self.order, client, "orders", "products")

    def test_reserve_inventory_does_not_charge_stock_twice_on_retry(self):
        client = FakeDynamoClient(
            error=FakeTransactionCanceledError(["None", "ConditionalCheckFailed"])
        )
        result = reserve_inventory.reserve_inventory(self.order, client, "orders", "products")
        self.assertTrue(result["inventoryReserved"])

    def test_temporary_payment_error_succeeds_on_third_attempt(self):
        table = FakePaymentOrdersTable()
        retry_order = {**self.order, "paymentScenario": "RETRY_THEN_SUCCESS"}
        with self.assertRaises(process_payment.PaymentTemporaryError):
            process_payment.process_payment(retry_order, table)
        with self.assertRaises(process_payment.PaymentTemporaryError):
            process_payment.process_payment(retry_order, table)
        result = process_payment.process_payment(retry_order, table)
        self.assertEqual(result["paymentStatus"], "APPROVED")
        self.assertEqual(result["paymentAttempts"], 3)

    def test_permanent_payment_error_does_not_succeed(self):
        with self.assertRaises(process_payment.PaymentPermanentError):
            process_payment.process_payment({**self.order, "paymentScenario": "FAIL"}, FakePaymentOrdersTable())

    def test_release_inventory_uses_one_transaction(self):
        client = FakeDynamoClient()
        result = release_inventory.release_inventory(
            {**self.order, "inventoryReserved": True}, client, "orders", "products"
        )
        self.assertTrue(result["inventoryReleased"])
        self.assertFalse(result["inventoryReserved"])
        self.assertEqual(len(client.calls), 1)
        self.assertEqual(len(client.calls[0]["TransactItems"]), 2)

    def test_update_order_status_returns_updated_order(self):
        table = FakeOrdersTable()
        result = update_order_status.update_order_status(
            {"order": self.order, "status": "FAILED", "failureReason": "InventoryNotEnough"},
            table,
        )
        self.assertEqual(result["status"], "FAILED")
        self.assertEqual(result["failureReason"], "InventoryNotEnough")

    def test_create_order_starts_workflow(self):
        original_workflow_arn = os.environ.get("ORDER_WORKFLOW_ARN")
        os.environ["ORDER_WORKFLOW_ARN"] = "arn:aws:states:demo:stateMachine:orders"
        try:
            table = FakeOrdersTable()
            result = orders_api.create_order(
                {
                    "customerId": "USER-10",
                    "productId": "PRODUCT-1",
                    "quantity": 2,
                },
                table,
                FakeWorkflowClient(),
            )
        finally:
            if original_workflow_arn is None:
                os.environ.pop("ORDER_WORKFLOW_ARN", None)
            else:
                os.environ["ORDER_WORKFLOW_ARN"] = original_workflow_arn

        self.assertEqual(result["status"], "PROCESSING")
        self.assertTrue(result["orderId"].startswith("ORDER-"))
        self.assertIn(result["orderId"], table.items)

    def test_shipping_failure_is_retried_by_sqs(self):
        with self.assertRaises(shipping_worker.ShippingProcessingError):
            shipping_worker.request_shipping(
                {"orderId": "ORDER-1001", "shippingScenario": "FAIL"},
                FakeOrdersTable(),
            )

    def test_state_machine_contains_compensation_path(self):
        definition = json.loads(
            (PROJECT_ROOT / "statemachine" / "order-processing.asl.json").read_text()
        )
        self.assertEqual(definition["StartAt"], "ValidateOrder")
        self.assertEqual(definition["States"]["ProcessPayment"]["Catch"][0]["Next"], "ReleaseInventory")
        self.assertEqual(definition["States"]["ReleaseInventory"]["Next"], "MarkFailedAfterPayment")


if __name__ == "__main__":
    unittest.main()
