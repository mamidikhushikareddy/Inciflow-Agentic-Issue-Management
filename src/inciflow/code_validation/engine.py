"""Bounded interpreter for pure Python functions; never executes submitted Python."""
from __future__ import annotations

import ast
import math
import time
from dataclasses import dataclass
from typing import Any

POLICY_VERSION = "pure-python-v1"
MAX_SOURCE = 12000
MAX_NODES = 350
MAX_STEPS = 1500
MAX_TESTS = 20
MAX_NUMBER = 1_000_000_000_000
MAX_STRING = 1024
ALLOWED_CALLS = {"abs", "round", "min", "max", "len"}
ALLOWED_NODES = (
    ast.Module, ast.FunctionDef, ast.arguments, ast.arg, ast.Return, ast.Assign,
    ast.If, ast.Expr, ast.IfExp, ast.Constant, ast.Name, ast.Load, ast.Store,
    ast.BinOp, ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod,
    ast.UnaryOp, ast.UAdd, ast.USub, ast.Not, ast.BoolOp, ast.And, ast.Or,
    ast.Compare, ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE,
    ast.Call,
)


class PolicyError(ValueError):
    """Invalid or unsupported construct."""


def scalar(value: Any) -> Any:
    if value is None or type(value) is bool:
        return value
    if type(value) is str and len(value) <= MAX_STRING:
        return value
    if type(value) is int and abs(value) <= MAX_NUMBER:
        return value
    if type(value) is float and math.isfinite(value) and abs(value) <= MAX_NUMBER:
        return value
    raise PolicyError("Value is not a supported bounded JSON scalar")


def numeric(value: Any) -> int | float:
    if type(value) not in (int, float):
        raise PolicyError("Arithmetic requires numeric operands")
    return scalar(value)


def parse(source: str, function: str) -> ast.FunctionDef:
    if not source.strip() or len(source) > MAX_SOURCE:
        raise PolicyError("Source must contain 1–12000 characters")
    if not function.isidentifier() or function.startswith("_") or function in ALLOWED_CALLS:
        raise PolicyError("Use a public function name distinct from the allowed built-ins")
    try:
        tree = ast.parse(source, mode="exec")
    except (SyntaxError, ValueError, RecursionError) as exc:
        raise PolicyError("Python syntax error") from exc
    nodes = list(ast.walk(tree))
    if len(nodes) > MAX_NODES:
        raise PolicyError(f"AST exceeds {MAX_NODES} nodes")
    if len(tree.body) != 1 or not isinstance(tree.body[0], ast.FunctionDef):
        raise PolicyError("Submit exactly one top-level function")
    fn = tree.body[0]
    if fn.name != function:
        raise PolicyError("Function name does not match requested name")
    args = fn.args
    if (fn.decorator_list or fn.returns or args.posonlyargs or args.kwonlyargs or
            args.vararg or args.kwarg or args.defaults or args.kw_defaults or
            getattr(fn, "type_params", []) or len(args.args) > 8 or any(a.annotation for a in args.args)):
        raise PolicyError("Use up to eight plain positional parameters, without defaults, annotations or decorators")
    for node in nodes:
        if not isinstance(node, ALLOWED_NODES):
            raise PolicyError(f"Forbidden or unsupported construct: {type(node).__name__}")
        if isinstance(node, ast.FunctionDef) and node is not fn:
            raise PolicyError("Nested functions are not supported")
        if isinstance(node, ast.Name) and node.id.startswith("_"):
            raise PolicyError("Private and dunder names are not allowed")
        if isinstance(node, ast.arg) and (node.arg.startswith("_") or node.arg in ALLOWED_CALLS):
            raise PolicyError("Invalid parameter name")
        if isinstance(node, ast.Assign):
            if len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name) or node.targets[0].id in ALLOWED_CALLS:
                raise PolicyError("Only single-variable assignments are allowed")
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in ALLOWED_CALLS or node.keywords or len(node.args) > 8:
                raise PolicyError("Only direct calls to abs, round, min, max and len are allowed")
        if isinstance(node, ast.Expr) and not (isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)):
            raise PolicyError("Expression statements are not allowed")
        if isinstance(node, ast.Constant):
            scalar(node.value)
    if len({a.arg for a in args.args}) != len(args.args):
        raise PolicyError("Duplicate function parameters")
    return fn


@dataclass
class Evaluator:
    variables: dict
    steps: int = 0

    def tick(self) -> None:
        self.steps += 1
        if self.steps > MAX_STEPS:
            raise PolicyError("Evaluation step budget exceeded")

    def expr(self, node: ast.AST):
        self.tick()
        if isinstance(node, ast.Constant):
            return scalar(node.value)
        if isinstance(node, ast.Name):
            if node.id not in self.variables:
                raise PolicyError("Unknown variable")
            return self.variables[node.id]
        if isinstance(node, ast.IfExp):
            return self.expr(node.body if self.expr(node.test) else node.orelse)
        if isinstance(node, ast.UnaryOp):
            x = self.expr(node.operand)
            if isinstance(node.op, ast.Not):
                return not x
            return scalar(-numeric(x) if isinstance(node.op, ast.USub) else numeric(x))
        if isinstance(node, ast.BoolOp):
            x = None
            for item in node.values:
                x = self.expr(item)
                if isinstance(node.op, ast.And) and not x:
                    break
                if isinstance(node.op, ast.Or) and x:
                    break
            return x
        if isinstance(node, ast.BinOp):
            a, b = self.expr(node.left), self.expr(node.right)
            op = node.op
            if isinstance(op, ast.Add) and type(a) is str and type(b) is str:
                return scalar(a + b)
            a, b = numeric(a), numeric(b)
            if isinstance(op, ast.Add): v = a + b
            elif isinstance(op, ast.Sub): v = a - b
            elif isinstance(op, ast.Mult): v = a * b
            elif isinstance(op, ast.Div): v = a / b
            elif isinstance(op, ast.FloorDiv): v = a // b
            elif isinstance(op, ast.Mod): v = a % b
            else: raise PolicyError("Unsupported arithmetic")
            return scalar(v)
        if isinstance(node, ast.Compare):
            left = self.expr(node.left)
            for op, item in zip(node.ops, node.comparators):
                right = self.expr(item)
                if isinstance(op, ast.Eq): ok = left == right
                elif isinstance(op, ast.NotEq): ok = left != right
                elif isinstance(op, ast.Lt): ok = left < right
                elif isinstance(op, ast.LtE): ok = left <= right
                elif isinstance(op, ast.Gt): ok = left > right
                elif isinstance(op, ast.GtE): ok = left >= right
                else: raise PolicyError("Unsupported comparison")
                if not ok:
                    return False
                left = right
            return True
        if isinstance(node, ast.Call):
            values = [self.expr(a) for a in node.args]
            name = node.func.id
            if name == "len" and len(values)==1 and type(values[0]) is str:
                return len(values[0])
            if name == "abs" and len(values)==1:
                return scalar(abs(numeric(values[0])))
            if name == "round" and len(values) in (1, 2):
                x = numeric(values[0])
                if len(values)==1: return scalar(round(x))
                if type(values[1]) is not int or not -12 <= values[1] <= 12:
                    raise PolicyError("Round precision must be an integer from -12 to 12")
                return scalar(round(x, values[1]))
            if name in ("min", "max") and len(values) >= 2:
                nums = [numeric(x) for x in values]
                return min(nums) if name == "min" else max(nums)
            raise PolicyError("Invalid built-in argument count or type")
        raise PolicyError("Unsupported expression")

    def block(self, statements: list[ast.stmt]) -> tuple[bool, Any]:
        for st in statements:
            self.tick()
            if isinstance(st, ast.Return):
                return True, self.expr(st.value) if st.value else None
            if isinstance(st, ast.Assign):
                self.variables[st.targets[0].id] = self.expr(st.value)
            elif isinstance(st, ast.If):
                returned, result = self.block(st.body if self.expr(st.test) else st.orelse)
                if returned: return True, result
            elif not isinstance(st, ast.Expr):
                raise PolicyError("Unsupported statement")
        return False, None


def equivalent(actual, expected) -> bool:
    if type(actual) is int and type(expected) is int:
        return actual == expected
    if type(actual) in (float, int) and type(expected) in (float, int):
        return math.isclose(actual, expected, rel_tol=1e-9, abs_tol=1e-9)
    return type(actual) is type(expected) and actual == expected


def validate(source: str, function: str, tests: list[dict]) -> dict:
    start = time.perf_counter()
    base = {"policy_version": POLICY_VERSION, "execution_mode": "bounded-ast-interpreter",
            "passed": 0, "failed": 0, "test_count": len(tests), "results": []}
    try:
        fn = parse(source, function)
        if not 1 <= len(tests) <= MAX_TESTS:
            raise PolicyError("Provide 1–20 independent test cases")
        for case in tests:
            if len(case["args"]) != len(fn.args.args):
                raise PolicyError("Each test must provide exactly the declared argument count")
            for value in case["args"]:
                scalar(value)
            scalar(case["expected"])
    except (PolicyError, RecursionError) as exc:
        return {**base, "status": "blocked", "static_check": "failed",
                "findings": [str(exc)], "duration_ms": round((time.perf_counter()-start)*1000, 2)}
    rows = []
    for i, case in enumerate(tests, 1):
        actual = None
        error = None
        try:
            calc = Evaluator(dict(zip([arg.arg for arg in fn.args.args], case["args"])))
            _, actual = calc.block(fn.body)
            ok = equivalent(actual, case["expected"])
        except (PolicyError, TypeError, ArithmeticError, RecursionError) as exc:
            ok = False
            error = type(exc).__name__
        rows.append({"case": i, "args": case["args"], "expected": case["expected"], "actual": actual,
                     "passed": ok, "error": error})
    passed = sum(row["passed"] for row in rows)
    return {**base, "status": "passed" if passed == len(tests) else "failed",
            "static_check": "passed", "findings": [], "passed": passed, "failed": len(tests)-passed,
            "results": rows, "duration_ms": round((time.perf_counter()-start)*1000, 2)}
