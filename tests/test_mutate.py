import ast

from taskaudit.dynamic.mutate import changed_lines, mutants

SRC = '''def f(xs, n):
    """Docstring with 2 numbers 3."""
    # a comment that must survive
    if not xs or n <= 0:
        raise ValueError("bad")
    total = 0
    for x in xs:
        total += x * 2
    xs.sort()
    return total // n == 1
'''


def ops(found):
    return {(m.line, m.operator) for m in found}


def test_every_mutant_parses_and_keeps_comments():
    found = mutants("f.py", SRC)
    assert found
    for m in found:
        ast.parse(m.source)
        assert "# a comment that must survive" in m.source
        assert m.source != SRC


def test_expected_operators():
    found = ops(mutants("f.py", SRC))
    assert (4, "drop `not`") in found
    assert (4, "`or` -> `and`") in found
    assert (4, "`<=` -> `<`") in found
    assert (5, "skip `raise`") in found
    assert (8, "`+=` -> `-=`") in found
    assert (8, "`*` -> `/`") in found
    assert (9, "skip call") in found
    assert (10, "`//` -> `/`") in found
    assert (10, "`==` -> `!=`") in found
    assert (10, "return `None`") in found


def test_docstrings_are_not_mutated():
    assert not [m for m in mutants("f.py", SRC) if m.line == 2]


def test_line_filter():
    found = mutants("f.py", SRC, lines={8})
    assert found and {m.line for m in found} == {8}


def test_operator_inside_longer_token_is_not_split():
    found = mutants("f.py", "a = b <= c\nd = e // f\n")
    afters = {m.after for m in found}
    assert "a = b < c" in afters
    assert "d = e / f" in afters
    assert not any("<<" in a or "///" in a for a in afters)


def test_unicode_before_the_operator():
    found = mutants("f.py", 's = "héllo" + x\n')
    assert any(m.after == 's = "héllo" - x' for m in found)


def test_limit_is_deterministic():
    a = mutants("f.py", SRC, limit=5, seed=1)
    b = mutants("f.py", SRC, limit=5, seed=1)
    assert len(a) == 5 and a == b


def test_syntax_error_gives_no_mutants():
    assert mutants("f.py", "def (:\n") == []


def test_changed_lines():
    assert changed_lines(None, "a\nb\n") is None
    assert changed_lines("a\nb\nc\n", "a\nB\nc\nd\n") == {2, 4}
