"""Regression tests for the bounded evaluator and governance decision input."""
import unittest
from inciflow.code_validation.engine import validate


class CodeValidationTests(unittest.TestCase):
    def test_valid_function_and_independent_cases(self):
        report = validate("def total(price, pct):\n    return round(price * (1 - pct / 100), 2)", "total",
                          [{"args":[100,20],"expected":80},{"args":[19.99,15],"expected":16.99}])
        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["passed"], 2)

    def test_incorrect_code_is_not_passing(self):
        report = validate("def total(x):\n    return x + 1", "total", [{"args":[1],"expected":1}])
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["failed"], 1)

    def test_unsupported_operations_are_blocked(self):
        examples = [
            "import os\ndef task(x):\n    return x",
            "def task(x):\n    return x.__class__",
            "def task(x):\n    return eval(x)",
            "def task(x):\n    return open(x)",
            "def task(x):\n    while True:\n        x = x + 1\n    return x",
            "def task(x):\n    return x ** 100000",
            "def task(x):\n    return task(x)",
            "def task(x):\n    return [x]",
            "def task(x=1):\n    return x",
        ]
        for source in examples:
            with self.subTest(source=source):
                report = validate(source, "task", [{"args":[1],"expected":1}])
                self.assertEqual(report["status"], "blocked")
                self.assertEqual(report["results"], [])

    def test_if_and_local_assignment(self):
        source = "def limit(x):\n    if x < 0:\n        return 0\n    y = min(x, 100)\n    return y"
        cases = [{"args":[-4],"expected":0},{"args":[5],"expected":5},{"args":[200],"expected":100}]
        self.assertEqual(validate(source, "limit", cases)["passed"], 3)

    def test_arithmetic_errors_fail_test_not_process(self):
        r = validate("def div(x):\n    return 1 / x", "div", [{"args":[0],"expected":0}])
        self.assertEqual(r["status"], "failed")
        self.assertEqual(r["results"][0]["error"], "ZeroDivisionError")

    def test_nonempty_oracle_and_exact_integers(self):
        src = "def f(x):\n    return x"
        self.assertEqual(validate(src, "f", [])["status"], "blocked")
        self.assertEqual(validate(src, "f", [{"args":[100000000000],"expected":100000000001}])["status"], "failed")

    def test_size_and_type_bounds(self):
        self.assertEqual(validate("def f(x):\n    return x", "f", [{"args":[[1]],"expected":1}])["status"], "blocked")
        self.assertEqual(validate("def f(x):\n    return x * x", "f", [{"args":[10000000],"expected":0}])["status"], "failed")
        self.assertEqual(validate("def f(x):\n    return x", "f", [{"args":[float("inf")],"expected":1}])["status"], "blocked")


if __name__ == "__main__":
    unittest.main()
