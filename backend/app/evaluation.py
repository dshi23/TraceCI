"""Per-batch scoring. Extra tests are written only after the model has finished."""
from math import ceil
from statistics import mean

from .db import TERMINAL

HOLDOUT = {
    'discount': '''import unittest
from orders import create_order

class Holdout(unittest.TestCase):
    def test_discounts_across_baskets(self):
        items = [{"price_cents": 123, "quantity": 3}, {"price_cents": 699, "quantity": 2}]
        for pct in (1, 7, 20, 33, 50, 90, 99, 100):
            with self.subTest(pct=pct):
                customer = {"id": "abc", "discount_percent": pct}
                self.assertEqual(create_order(items, customer),
                                 {"customer_id": "abc", "total_cents": 1767 * (100 - pct) // 100})
''',
    'shipping': '''import unittest
from shipping import shipping_cost

class Holdout(unittest.TestCase):
    def test_fee_and_pickup_boundaries(self):
        for cents in (0, 1, 4999, 5000, 5001, 9000):
            for pickup in (True, False):
                with self.subTest(cents=cents, pickup=pickup):
                    self.assertEqual(shipping_cost(cents, pickup),
                                     0 if pickup or cents >= 5000 else 599)
''',
    'pagination': '''import unittest
from pagination import paginate

class Holdout(unittest.TestCase):
    def test_reconstruct_without_gaps(self):
        items = list(range(37))
        for size in (1, 2, 4, 8, 10, 37, 38):
            with self.subTest(size=size):
                pages = [paginate(items, i, size) for i in range(1, 39)]
                self.assertEqual([i for page in pages for i in page], items)
                self.assertEqual(pages[0], items[:size])
''',
}


def score(rows):
    first = rows[0]
    finished = [r for r in rows if r['status'] in TERMINAL]
    durations = sorted(r['duration_seconds'] for r in finished if r['duration_seconds'] > 0)
    passed = sum(r['status'] == 'succeeded' and r['heldout'] == 1 for r in rows)
    complete = len(finished) == len(rows)
    # A missing provider usage block is unknown, not a zero-cost completion.
    metered = all(r['input_tokens'] is not None and r['output_tokens'] is not None for r in rows)
    return {
        'id': first['batch'], 'mode': first['mode'], 'model': first['model'],
        'created_at': first['created_at'], 'finished': len(finished), 'total': len(rows),
        'complete': complete, 'verified': passed,
        'verified_rate': round(passed / len(rows), 4) if complete else None,
        'visible_only': sum(r['heldout'] == 0 for r in rows),
        'mean_duration_seconds': round(mean(durations), 3) if durations else None,
        'p95_seconds': durations[ceil(len(durations)*.95)-1] if durations else None,
        'input_tokens': sum(r['input_tokens'] for r in rows) if metered else None,
        'output_tokens': sum(r['output_tokens'] for r in rows) if metered else None,
        'results': [dict(r) for r in rows]
    }
