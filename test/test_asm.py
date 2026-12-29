# SPDX-FileCopyrightText: © 2026 a1lk0r
# SPDX-License-Identifier: Apache-2.0
"""Assembler unit tests. Run with: pytest test_asm.py"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
from peasm import AsmError, assemble  # noqa: E402


def test_labels_forward_and_back():
    assert assemble("a: jmp b\nb: djnz r1, a") == [0x5001, 0x6200]


@pytest.mark.parametrize("n", [2, 3, 255, 256, 257, 258, 300, 1000, 65537])
def test_delay_is_exact(n):
    w = assemble(f"delay r0, {n}")
    count = (w[0] & 255) | ((w[1] & 255) << 8 if len(w) == 3 else 0)
    assert len(w) - 1 + count == n
    assert w[-1] & 0xFF == len(w) - 1       # djnz jumps to itself


def test_aliases_defines_and_sync():
    assert assemble(".pin TX uo3\n.equ N 4\nset.s TX\nldi r1, N*2", {"N": 5}) == [0x1A88, 0x820A]


@pytest.mark.parametrize("a,b,want", [(0, 0, [4]), (0, 1, [4]), (1, 0, [1, 3]), (1, 1, [1, 2])])
def test_conditionals_nest(a, b, want):
    src = ".if A\nldi r0, 1\n.if B\nldi r0, 2\n.else\nldi r0, 3\n.endif\n.else\nldi r0, 4\n.endif"
    assert [w & 255 for w in assemble(src, {"A": a, "B": b})] == want


@pytest.mark.parametrize("src", [
    ".if 1", ".endif", ".else", ".if 1\n.else\n.else\n.endif",
    "set uio0, uio5", "ldi r0, 256", "foo", "jmp nowhere", "ldi r4, 1", "x: nop\nx: nop",
    "out uio0, r0, od, diff", ".equ A 1/0", "nop.x", "push", "in r0, uio0, lsb", ".pin A r0",
    "\n".join(["nop"] * 129)])
def test_errors_are_reported(src):
    with pytest.raises(AsmError):
        assemble(src)
