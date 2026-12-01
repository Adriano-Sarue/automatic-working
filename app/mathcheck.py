"""Verificação local de cálculos: avalia expressões de forma SEGURA (sem eval)."""
import ast
import math
import operator as op
import re

_BIN = {ast.Add: op.add, ast.Sub: op.sub, ast.Mult: op.mul, ast.Div: op.truediv,
        ast.Pow: op.pow, ast.Mod: op.mod, ast.FloorDiv: op.floordiv}
_UN = {ast.USub: op.neg, ast.UAdd: op.pos}
_FUNCS = {"sqrt": math.sqrt, "sin": math.sin, "cos": math.cos, "tan": math.tan, "log": math.log10,
          "ln": math.log, "log10": math.log10, "abs": abs, "exp": math.exp, "round": round,
          "radians": math.radians, "degrees": math.degrees, "asin": math.asin, "acos": math.acos, "atan": math.atan}
_CONST = {"pi": math.pi, "e": math.e}


def _ev(n, depth=0):
    if depth > 40:
        raise ValueError("expressão profunda demais")
    if isinstance(n, ast.Expression):
        return _ev(n.body, depth + 1)
    if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) and not isinstance(n.value, bool):
        return n.value
    if isinstance(n, ast.BinOp) and type(n.op) in _BIN:
        a, b = _ev(n.left, depth + 1), _ev(n.right, depth + 1)
        if isinstance(n.op, ast.Pow) and abs(b) > 100:
            raise ValueError("potência grande demais")
        return _BIN[type(n.op)](a, b)
    if isinstance(n, ast.UnaryOp) and type(n.op) in _UN:
        return _UN[type(n.op)](_ev(n.operand, depth + 1))
    if isinstance(n, ast.Name) and n.id in _CONST:
        return _CONST[n.id]
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in _FUNCS and not n.keywords:
        return _FUNCS[n.func.id](*[_ev(a, depth + 1) for a in n.args])
    raise ValueError("expressão não permitida")


def _clean_expr(s: str) -> str:
    s = s.strip().replace("×", "*").replace("÷", "/").replace("−", "-").replace("^", "**").replace("√", "sqrt")
    s = s.replace(",", ".") if re.fullmatch(r"[\d\s.,+\-*/()]*", s) and s.count(",") and "." not in s else s
    return s


def evaluate(expr: str):
    return float(_ev(ast.parse(_clean_expr(expr), mode="eval")))


def parse_number(s):
    """Extrai o primeiro número de um texto como '12,5 m/s' ou '3/4'."""
    if s is None:
        return None
    s = str(s).replace("−", "-").replace(" ", "")
    m = re.search(r"-?\d+(?:[.,]\d+)?(?:/\d+(?:[.,]\d+)?)?", s)
    if not m:
        return None
    t = m.group(0)
    try:
        if "/" in t:
            a, b = t.split("/")
            return float(a.replace(",", ".")) / float(b.replace(",", "."))
        return float(t.replace(",", "."))
    except (ValueError, ZeroDivisionError):
        return None


def verify(expr, claimed):
    """Retorna {"status": "ok"|"divergente"|"nao_verificavel", "computed": x}"""
    if not expr or claimed in (None, ""):
        return {"status": "nao_verificavel"}
    try:
        computed = evaluate(str(expr))
    except Exception:
        return {"status": "nao_verificavel"}
    want = parse_number(claimed)
    if want is None:
        return {"status": "nao_verificavel", "computed": computed}
    tol = max(1e-6, abs(want) * 0.011)  # 1,1% cobre arredondamentos
    ok = abs(computed - want) <= tol
    return {"status": "ok" if ok else "divergente", "computed": round(computed, 6)}
