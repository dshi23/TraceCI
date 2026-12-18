import pytest

from app.scenarios import SCENARIOS
from app.source_policy import validate_source


@pytest.mark.parametrize('scenario', list(SCENARIOS.values()), ids=list(SCENARIOS))
def test_original_and_expected_repairs_are_allowed(scenario):
    validate_source(scenario.source)
    validate_source(scenario.source.replace(scenario.old, scenario.new))


@pytest.mark.parametrize('source', [
    'import unittest\nunittest.TestCase.assertEqual = lambda *a: None',
    'def total():\n    return __import__("os").system("id")',
    'def total():\n    return open("/workspace/test_regression.py").read()',
    'def total():\n    return ().__class__.__base__.__subclasses__()',
    'print("Ran 6 tests\\n\\nOK")',
    'def total():\n    exec("pass")',
    'def total():\n    return getattr({}, "get")("x")',
    '@sum\ndef total():\n    return 0',
    'def total(x=sum([1])):\n    return x',
])
def test_execution_and_test_tampering_are_rejected(source):
    with pytest.raises(ValueError):
        validate_source(source)
