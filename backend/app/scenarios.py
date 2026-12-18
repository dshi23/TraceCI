"""Immutable, reviewed fixture programs. Demo repairs are deterministic, never AI claims."""
from dataclasses import dataclass
from pathlib import Path
import hashlib

@dataclass(frozen=True)
class Scenario:
    id: str
    name: str
    description: str
    filename: str
    source: str
    tests: str
    old: str
    new: str
    diagnosis: str
    branch: str
    original_path: str = ""

    @property
    def commit_sha(self):
        return hashlib.sha1((self.source + self.tests).encode()).hexdigest()[:40]

    def prepare(self, workdir: Path):
        workdir.mkdir(parents=True, exist_ok=True)
        workdir.chmod(0o755)
        for name, contents in [(self.filename,self.source),('test_regression.py',self.tests)]:
            path = workdir / name
            path.write_text(contents)
            path.chmod(0o644)

SCENARIOS = {
    'discount': Scenario(
        id='discount', name='Discount dropped during refactor',
        description='A checkout refactor stops applying the customer discount. Investigate a failing order-total regression.',
        filename='orders.py', branch='refactor/checkout-pricing',
        source='''def calculate_total(items, discount_percent=0):
    subtotal = sum(item["price_cents"] * item["quantity"] for item in items)
    return subtotal * (100 - discount_percent) // 100


def create_order(items, customer):
    total = calculate_total(items)
    return {"customer_id": customer["id"], "total_cents": total}
''',
        tests='''import unittest
from orders import calculate_total, create_order

class OrderTests(unittest.TestCase):
    def setUp(self):
        self.items = [{"price_cents": 5000, "quantity": 2}]
    def test_create_order_with_discount(self):
        order = create_order(self.items, {"id": "customer-1", "discount_percent": 10})
        self.assertEqual(order["total_cents"], 9000)
    def test_no_discount(self):
        self.assertEqual(create_order(self.items, {"id": "customer-2", "discount_percent": 0})["total_cents"], 10000)
    def test_legacy_customer_without_discount(self):
        self.assertEqual(create_order(self.items, {"id": "customer-3"})["total_cents"], 10000)
    def test_empty_cart(self):
        self.assertEqual(calculate_total([], 10), 0)
    def test_quantities(self):
        self.assertEqual(calculate_total([{"price_cents": 300, "quantity": 3}], 10), 810)
    def test_customer_id_preserved(self):
        self.assertEqual(create_order([], {"id": "c1"})["customer_id"], "c1")
''',
        old='total = calculate_total(items)',
        new='total = calculate_total(items, discount_percent=customer.get("discount_percent", 0))',
        diagnosis='The checkout refactor added discount_percent to calculate_total(), but create_order() still calls it without the customer discount. The existing discount regression reproduces a 10000-cent total instead of 9000. Pass the optional customer discount through while preserving legacy customers without that field.',
    ),
    'shipping': Scenario(
        id='shipping', name='Free shipping boundary regression',
        description='Orders exactly at the free-shipping threshold are incorrectly charged a delivery fee.',
        filename='shipping.py',branch='fix/shipping-threshold',
        source='''FREE_SHIPPING_THRESHOLD = 5000
SHIPPING_FEE = 599


def shipping_cost(subtotal_cents, is_pickup=False):
    if is_pickup:
        return 0
    if subtotal_cents > FREE_SHIPPING_THRESHOLD:
        return 0
    return SHIPPING_FEE
''',
        tests='''import unittest
from shipping import shipping_cost

class ShippingTests(unittest.TestCase):
    def test_exact_threshold_is_free(self):
        self.assertEqual(shipping_cost(5000), 0)
    def test_above_threshold_is_free(self):
        self.assertEqual(shipping_cost(5001), 0)
    def test_below_threshold_pays_fee(self):
        self.assertEqual(shipping_cost(4999), 599)
    def test_small_order_pays_fee(self):
        self.assertEqual(shipping_cost(100), 599)
    def test_pickup_is_always_free(self):
        self.assertEqual(shipping_cost(100, is_pickup=True), 0)
''',
        old='subtotal_cents > FREE_SHIPPING_THRESHOLD',new='subtotal_cents >= FREE_SHIPPING_THRESHOLD',
        diagnosis='The shipping rule uses a strict greater-than comparison, excluding orders exactly at the 5000-cent free-shipping threshold. The boundary regression fails while above- and below-threshold cases pass. Use an inclusive comparison to match the documented eligibility rule.',
    ),
    'pagination': Scenario(
        id='pagination', name='Pagination drops the final item',
        description='A pagination endpoint returns one fewer record than requested due to a slice-boundary bug.',
        filename='pagination.py',branch='refactor/list-endpoint',
        source='''def paginate(items, page=1, page_size=3):
    if page < 1 or page_size < 1:
        raise ValueError("page and page_size must be positive")
    start = (page - 1) * page_size
    end = start + page_size - 1
    return items[start:end]
''',
        tests='''import unittest
from pagination import paginate

class PaginationTests(unittest.TestCase):
    def test_first_page(self):
        self.assertEqual(paginate([1, 2, 3, 4, 5, 6], 1, 3), [1, 2, 3])
    def test_second_page(self):
        self.assertEqual(paginate([1, 2, 3, 4, 5, 6], 2, 3), [4, 5, 6])
    def test_last_partial_page(self):
        self.assertEqual(paginate([1, 2, 3, 4], 2, 3), [4])
    def test_empty_input(self):
        self.assertEqual(paginate([], 1, 3), [])
    def test_out_of_range(self):
        self.assertEqual(paginate([1], 9, 3), [])
    def test_invalid_page(self):
        with self.assertRaises(ValueError):
            paginate([1], 0, 3)
''',
        old='end = start + page_size - 1',new='end = start + page_size',
        diagnosis='Python slice end indexes are exclusive. Subtracting one from the calculated page boundary drops the final item on each full page. The first- and second-page regression tests reproduce the missing records; removing the subtraction restores the requested page size without changing validation.',
    ),
}
