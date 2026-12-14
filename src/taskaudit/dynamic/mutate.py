"""Generate mutants of Python source: small, plausible mistakes a wrong solution would make.

Mutations are applied as text splices at the exact positions the AST reports,
so the rest of the file keeps its formatting and comments and the mutant runs
under whatever Python version the task's container has.

Only lines in ``lines`` are mutated (by default, the lines the reference
solution wrote), so the score measures how well the tests check *the
solution*, not the repository's untouched code.
"""

from __future__ import annotations

import ast
import random
import re
from collections.abc import Iterator
from dataclasses import dataclass

_BINOP = {
    ast.Add: ("+", "-"),
    ast.Sub: ("-", "+"),
    ast.Mult: ("*", "/"),
    ast.Div: ("/", "*"),
    ast.FloorDiv: ("//", "/"),
    ast.Mod: ("%", "//"),
}
_AUG = {
    ast.Add: ("+=", "-="),
    ast.Sub: ("-=", "+="),
    ast.Mult: ("*=", "/="),
    ast.Div: ("/=", "*="),
}
_CMP = {
    ast.Lt: ("<", "<="),
    ast.LtE: ("<=", "<"),
    ast.Gt: (">", ">="),
    ast.GtE: (">=", ">"),
    ast.Eq: ("==", "!="),
    ast.NotEq: ("!=", "=="),
    ast.Is: ("is", "is not"),
    ast.IsNot: ("is not", "is"),
    ast.In: ("in", "not in"),
    ast.NotIn: ("not in", "in"),
}
_BOOL = {ast.And: ("and", "or"), ast.Or: ("or", "and")}


@dataclass(frozen=True)
class Mutant:
    path: str
    line: int
    operator: str
    before: str  # the original source line
    after: str  # the mutated source line(s)
    source: str  # the whole mutated file

    @property
    def description(self) -> str:
        return f"{self.path}:{self.line} {self.operator}"


@dataclass(frozen=True)
class _Edit:
    start: int  # byte offsets into the source
    end: int
    text: str
    line: int
    operator: str


class _Source:
    def __init__(self, text: str):
        self.text = text
        self.data = text.encode()
        self.line_starts = [0]
        for i, byte in enumerate(self.data):
            if byte == 0x0A:
                self.line_starts.append(i + 1)

    def offset(self, lineno: int, col: int) -> int:
        return self.line_starts[lineno - 1] + col

    def start(self, node: ast.AST) -> int:
        return self.offset(node.lineno, node.col_offset)

    def end(self, node: ast.AST) -> int:
        return self.offset(node.end_lineno, node.end_col_offset)

    def slice(self, start: int, end: int) -> str:
        return self.data[start:end].decode()

    def apply(self, edit: _Edit) -> str:
        return (self.data[: edit.start] + edit.text.encode() + self.data[edit.end :]).decode()

    def line_text(self, text: str, lineno: int) -> str:
        return text.splitlines()[lineno - 1].strip() if text else ""


def _token_between(src: _Source, a: ast.AST, b: ast.AST, token: str) -> tuple[int, int] | None:
    """Byte span of ``token`` in the gap between nodes ``a`` and ``b``."""
    gap_start, gap_end = src.end(a), src.start(b)
    gap = src.slice(gap_start, gap_end)
    if token.isalpha() or " " in token:
        pattern = r"\b" + r"\s+".join(map(re.escape, token.split())) + r"\b"
    else:
        # Don't match '<' inside '<=' or '/' inside '//'.
        pattern = r"(?<![<>=!/*%+\-])" + re.escape(token) + r"(?![<>=/*])"
    match = re.search(pattern, gap)
    if not match:
        return None
    start = gap_start + len(gap[: match.start()].encode())
    return start, start + len(match.group().encode())


def _edits(src: _Source, tree: ast.AST, lines: set[int] | None) -> Iterator[_Edit]:
    def wanted(node: ast.AST) -> bool:
        return lines is None or node.lineno in lines

    docstrings = {
        id(body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        and (body := node.body)
        and isinstance(body[0], ast.Expr)
        and isinstance(body[0].value, ast.Constant)
    }

    for node in ast.walk(tree):
        if not hasattr(node, "lineno") or not wanted(node):
            continue

        if isinstance(node, ast.BinOp) and type(node.op) in _BINOP:
            old, new = _BINOP[type(node.op)]
            span = _token_between(src, node.left, node.right, old)
            if span:
                yield _Edit(*span, new, node.lineno, f"`{old}` -> `{new}`")

        elif isinstance(node, ast.AugAssign) and type(node.op) in _AUG:
            old, new = _AUG[type(node.op)]
            span = _token_between(src, node.target, node.value, old)
            if span:
                yield _Edit(*span, new, node.lineno, f"`{old}` -> `{new}`")

        elif isinstance(node, ast.Compare):
            operands = [node.left, *node.comparators]
            for i, op in enumerate(node.ops):
                if type(op) not in _CMP:
                    continue
                old, new = _CMP[type(op)]
                span = _token_between(src, operands[i], operands[i + 1], old)
                if span:
                    yield _Edit(*span, new, node.lineno, f"`{old}` -> `{new}`")

        elif isinstance(node, ast.BoolOp):
            old, new = _BOOL[type(node.op)]
            for a, b in zip(node.values, node.values[1:], strict=False):
                span = _token_between(src, a, b, old)
                if span:
                    yield _Edit(*span, new, node.lineno, f"`{old}` -> `{new}`")

        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            operand = src.slice(src.start(node.operand), src.end(node.operand))
            yield _Edit(src.start(node), src.end(node), operand, node.lineno, "drop `not`")

        elif isinstance(node, ast.Constant) and id(node) not in docstrings:
            value = node.value
            if isinstance(value, bool):
                yield _Edit(
                    src.start(node), src.end(node), str(not value), node.lineno,
                    f"`{value}` -> `{not value}`",
                )  # fmt: skip
            elif isinstance(value, int):
                new = "1" if value == 0 else str(value + 1)
                yield _Edit(
                    src.start(node), src.end(node), new, node.lineno, f"`{value}` -> `{new}`"
                )

        elif isinstance(node, ast.Return) and node.value is not None:
            if not (isinstance(node.value, ast.Constant) and node.value.value is None):
                yield _Edit(
                    src.start(node.value), src.end(node.value), "None", node.lineno,
                    "return `None`",
                )  # fmt: skip

        elif isinstance(node, ast.Raise):
            yield _Edit(src.start(node), src.end(node), "pass", node.lineno, "skip `raise`")

        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            yield _Edit(src.start(node), src.end(node), "pass", node.lineno, "skip call")


def mutants(
    path: str,
    text: str,
    lines: set[int] | None = None,
    limit: int | None = None,
    seed: int = 0,
) -> list[Mutant]:
    """Mutants of ``text``, restricted to ``lines`` (1-based) if given.

    Mutants that don't parse are dropped. If there are more than ``limit``,
    a deterministic sample is returned, in source order.
    """
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    src = _Source(text)
    edits = list(dict.fromkeys(_edits(src, tree, lines)))
    if limit is not None and len(edits) > limit:
        edits = sorted(random.Random(seed).sample(edits, limit), key=lambda e: e.start)
    else:
        edits.sort(key=lambda e: e.start)

    out = []
    for edit in edits:
        mutated = src.apply(edit)
        try:
            ast.parse(mutated)
        except SyntaxError:
            continue
        before = src.line_text(text, edit.line)
        after = src.line_text(mutated, edit.line)
        out.append(Mutant(path, edit.line, edit.operator, before, after, mutated))
    return out


def changed_lines(original: str | None, solved: str) -> set[int] | None:
    """1-based line numbers of ``solved`` that differ from ``original``.

    Returns None (meaning every line) for a file the solution created.
    """
    if original is None:
        return None
    import difflib

    changed: set[int] = set()
    matcher = difflib.SequenceMatcher(a=original.splitlines(), b=solved.splitlines())
    for tag, _, _, j1, j2 in matcher.get_opcodes():
        if tag in ("replace", "insert"):
            changed.update(range(j1 + 1, j2 + 1))
    return changed
