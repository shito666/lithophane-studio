"""扫描源码里的中文字符串, 报告它们出现的上下文, 用来决定翻译/包裹策略。

用法:
    python tools/i18n_scan.py            # 汇总统计
    python tools/i18n_scan.py --list     # 列出每条字符串 + 文件:行号 + 上下文类型
    python tools/i18n_scan.py --risky    # 只列"可能不是纯展示"的用法(比较/字典键/下标/正则)
"""
from __future__ import annotations

import argparse
import ast
import io
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TARGETS = [
    "lithophane/app.py",
    "lithophane/crop_editor.py",
    "lithophane/params.py",
    "lithophane/pipeline.py",
    "lithophane/image_ops.py",
    "lithophane/threemf.py",
    "lithophane/geometry.py",
    "lithophane/preview.py",
    "lithophane_studio.py",
]
CJK = re.compile(r"[\u4e00-\u9fff]")


def docstring_ids(tree) -> set[int]:
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                out.add(id(body[0].value))
    return out


def classify(parent) -> str:
    if isinstance(parent, ast.JoinedStr):
        return "f-string"
    if isinstance(parent, ast.Compare):
        return "compare"
    if isinstance(parent, ast.Dict):
        return "dict"
    if isinstance(parent, ast.Subscript):
        return "subscript"
    if isinstance(parent, ast.Call):
        f = parent.func
        name = getattr(f, "id", None) or getattr(f, "attr", None) or ""
        if name in ("compile", "match", "search", "fullmatch", "sub", "split", "findall"):
            return "regex"
        if name in ("getattr", "setattr", "hasattr"):
            return "attr"
        return "call"
    if isinstance(parent, ast.keyword):
        return "keyword"
    if isinstance(parent, ast.BinOp):
        return "binop"
    if isinstance(parent, ast.If) or isinstance(parent, ast.IfExp):
        return "condition"
    return type(parent).__name__


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--risky", action="store_true")
    args = ap.parse_args()

    rows = []
    for rel in TARGETS:
        path = os.path.join(ROOT, rel)
        src = io.open(path, encoding="utf-8").read()
        tree = ast.parse(src)
        skip = docstring_ids(tree)
        parent_of = {}
        for node in ast.walk(tree):
            for child in ast.iter_child_nodes(node):
                parent_of[id(child)] = node
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
                continue
            if id(node) in skip or not CJK.search(node.value):
                continue
            ctx = classify(parent_of.get(id(node)))
            rows.append((rel, node.lineno, ctx, node.value))

    if args.risky:
        rows = [r for r in rows if r[2] in ("compare", "dict", "subscript", "regex", "condition", "attr")]
    if args.list or args.risky:
        for rel, line, ctx, s in rows:
            s = s.replace("\n", "\\n")
            print(f"{rel}:{line}\t{ctx}\t{s}")
    else:
        from collections import Counter
        c = Counter(r[2] for r in rows)
        print(f"{len(rows)} 处中文字符串")
        for ctx, n in c.most_common():
            print(f"  {ctx:12s} {n}")
        print(f"unique: {len(set(r[3] for r in rows))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
