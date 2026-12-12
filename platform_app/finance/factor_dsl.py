"""Causal expressions over aligned daily price and security panels."""

import ast
import operator
import math
import numpy as np
import pandas as pd

FIELDS = set("open close high low volume amount turnover roe_pit dividend_yield_pit event_sentiment_5d event_sentiment_decay event_intensity_5d news_impact pe_ttm pb dividend_yield roe revenue_yoy profit_yoy news_driven_score".split())
WINDOW = {"ts_mean": "mean", "ts_std": "std", "ts_min": "min", "ts_max": "max"}
ARITY = {
    **dict.fromkeys((*WINDOW, "ts_return", "delay", "ts_ratio"), 2),
    "delta":2,"ts_rank":2,"ts_corr":3,"decay_linear":2,
    "cs_rank": 1,
    "cs_zscore": 1,
    "abs": 1,
    "clip": 3,
}
OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}


class FormulaError(ValueError):
    def __init__(self, token):
        self.token = token
        super().__init__("公式含未来引用或不支持的写法，请使用白名单中的历史算子。")


def validate(expression):
    if not isinstance(expression, str) or not 0 < len(expression) <= 2000:
        raise FormulaError("公式长度")
    try:
        root = ast.parse(expression.strip(), mode="eval").body
    except (SyntaxError, RecursionError, ValueError):
        raise FormulaError("公式语法") from None
    if sum(1 for _ in ast.walk(root)) > 160:
        raise FormulaError("公式过长")

    def check(node):
        if isinstance(node, ast.Name) and node.id in FIELDS:
            return
        if (
            isinstance(node, ast.Constant)
            and type(node.value) in (int, float)
            and abs(node.value) <= 1e8
        ):
            return
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            return check(node.operand)
        if isinstance(node, ast.BinOp) and type(node.op) in OPS:
            check(node.left)
            check(node.right)
            return
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            name = node.func.id
            if name in ARITY and len(node.args) == ARITY[name] and not node.keywords:
                if name in (*WINDOW, "ts_return", "delay","delta","ts_rank","ts_corr","decay_linear"):
                    n = node.args[-1]
                    if (
                        not isinstance(n, ast.Constant)
                        or type(n.value) != int
                        or not (0 if name == "delay" else 1) <= n.value <= 252
                    ):
                        raise FormulaError(ast.unparse(node))
                for arg in node.args:
                    check(arg)
                return
        raise FormulaError(ast.unparse(node)[:120])

    check(root)
    return root


def calculate(expression, fields):
    root = validate(expression)

    def panel(x):
        return x if isinstance(x, pd.DataFrame) else fields["close"] * 0 + x

    def walk(n):
        if isinstance(n, ast.Name):
            return fields[n.id]
        if isinstance(n, ast.Constant):
            return n.value
        if isinstance(n, ast.UnaryOp):
            return -walk(n.operand) if isinstance(n.op, ast.USub) else walk(n.operand)
        if isinstance(n, ast.BinOp):
            return OPS[type(n.op)](panel(walk(n.left)), walk(n.right))
        name = n.func.id
        x, *args = map(walk, n.args)
        x = panel(x)
        if name in WINDOW:
            return getattr(x.rolling(args[0]), WINDOW[name])()
        if name == "delta":
            return x.diff(args[0])
        if name == "ts_rank":
            return x.rolling(args[0]).rank(pct=True)
        if name == "ts_corr":
            return x.rolling(args[1]).corr(panel(args[0]))
        if name == "decay_linear":
            weights=np.arange(1,args[0]+1)
            return x.rolling(args[0]).apply(lambda a: np.dot(a,weights)/weights.sum(),raw=True)
        if name == "ts_return":
            return x / x.shift(args[0]) - 1
        if name == "delay":
            return x.shift(args[0])
        if name == "ts_ratio":
            return x / args[0]
        if name == "cs_rank":
            return x.rank(axis=1, pct=True)
        if name == "cs_zscore":
            return x.sub(x.mean(axis=1), axis=0).div(x.std(axis=1), axis=0)
        if name == "clip":
            return x.clip(*args)
        return x.abs()

    return panel(walk(root)).astype(float).replace([np.inf, -np.inf], np.nan)
