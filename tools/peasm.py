#!/usr/bin/env python3
# SPDX-FileCopyrightText: © 2026 a1lk0r
# SPDX-License-Identifier: Apache-2.0
"""Assembler for the protocol emulator. The language is described in docs/isa.md.

    peasm.py prog.pasm                    print a listing
    peasm.py prog.pasm -o prog.hex        write one 16-bit hex word per line
    peasm.py prog.pasm -D BAUD=9600       override a .equ constant
"""
import argparse
import ast
import operator
import re
import sys

PINS = {**{f"uio{i}": i for i in range(8)}, **{f"ui{i}": 8 + i for i in range(8)},
        **{f"uo{i}": 8 + i for i in range(8)}}
JUMPS = {"jmp": 0, "jf": 1, "jnf": 2, "jempty": 3, "jfull": 4, "jlate": 5, "call": 6}
ALU = {"mov": 0, "add": 1, "sub": 2, "and": 3, "or": 4, "xor": 5, "shl": 6, "shr": 7,
       "swap": 8, "not": 9, "cmpeq": 10, "cmplt": 11, "par": 12}
TIMER = {"period": 0, "phase": 1, "start": 2, "rdtimer": 3}
BINOPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
          ast.FloorDiv: operator.floordiv, ast.Div: operator.floordiv, ast.Mod: operator.mod,
          ast.LShift: operator.lshift, ast.RShift: operator.rshift,
          ast.BitAnd: operator.and_, ast.BitOr: operator.or_, ast.BitXor: operator.xor}


class AsmError(Exception):
    pass


def evaluate(text, names):
    """Integer expression over constants and labels. '/' rounds down."""
    def walk(n):
        if isinstance(n, ast.Constant) and type(n.value) is int:
            return n.value
        if isinstance(n, ast.Name):
            if n.id not in names:
                raise AsmError(f"unknown name '{n.id}'")
            return names[n.id]
        if isinstance(n, ast.BinOp) and type(n.op) in BINOPS:
            return BINOPS[type(n.op)](walk(n.left), walk(n.right))
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub):
            return -walk(n.operand)
        raise AsmError(f"bad expression '{text}'")
    try:
        return walk(ast.parse(text.strip(), mode="eval").body)
    except (SyntaxError, ZeroDivisionError) as e:
        raise AsmError(f"bad expression '{text}'") from e


class Assembler:
    def __init__(self, defines=None, size=128):
        self.defines = dict(defines or {})
        self.size = size

    # ---- operand helpers ----
    def num(self, text, lo, hi):
        v = evaluate(text, self.names)
        if not lo <= v <= hi:
            raise AsmError(f"'{text}' = {v} is outside {lo}..{hi}")
        return v

    def reg(self, text):
        if not re.fullmatch(r"r[0-3]", text):
            raise AsmError(f"expected r0-r3, got '{text}'")
        return int(text[1])

    def pin(self, text):
        return PINS[text] if text in PINS else self.num(text, 0, 15)

    def addr(self, text):
        return self.num(text, 0, self.size - 1)

    @staticmethod
    def options(args, allowed):
        for a in args:
            if a not in allowed:
                raise AsmError(f"unknown option '{a}'")
        if len(set(args)) != len(args):
            raise AsmError("repeated option")
        return sum(allowed[a] for a in args)

    # ---- one instruction to words ----
    def encode(self, op, a, sync):
        s = 0x800 if sync else 0

        def need(n, most=None):
            if not n <= len(a) <= (n if most is None else most):
                raise AsmError(f"wrong number of operands for '{op}'")

        if op in ("nop", "halt"):
            need(0)
            return [s | (0x100 if op == "halt" else 0)]
        if op in ("set", "clr", "drv", "rel"):
            need(1, 4)
            pins = [self.pin(x) for x in a]
            if len({p >> 2 for p in pins}) != 1:
                raise AsmError("pins must be in the same group of four")
            mask = 0
            for p in pins:
                mask |= 1 << (p & 3)
            val = mask if op in ("set", "drv") else 0
            oe = 0x400 if op in ("drv", "rel") else 0
            return [0x1000 | s | oe | (pins[0] >> 2) << 8 | mask << 4 | val]
        if op in ("pins", "dirs"):
            need(3)
            return [0x1000 | s | (0x400 if op == "dirs" else 0) | self.num(a[0], 0, 3) << 8
                    | self.num(a[1], 0, 15) << 4 | self.num(a[2], 0, 15)]
        if op == "out":
            need(2, 4)
            f = self.options(a[2:], {"msb": 0x100, "od": 0x80, "diff": 0x40})
            if f & 0xC0 == 0xC0:
                raise AsmError("'od' and 'diff' cannot be combined")
            return [0x2000 | s | self.reg(a[1]) << 9 | f | self.pin(a[0])]
        if op == "in":
            need(2, 3)
            return [0x3000 | s | self.reg(a[0]) << 9 | self.options(a[2:], {"msb": 0x100})
                    | self.pin(a[1])]
        if op in ("wait", "edge"):
            need(2, 3)
            return [0x4000 | s | self.num(a[1], 0, 1) << 10 | (0x200 if op == "edge" else 0)
                    | self.options(a[2:], {"tmo": 0x100}) | self.pin(a[0])]
        if op in JUMPS:
            need(1)
            return [0x5000 | s | JUMPS[op] << 8 | self.addr(a[0])]
        if op == "ret":
            need(0)
            return [0x5700 | s]
        if op == "djnz":
            need(2)
            return [0x6000 | s | self.reg(a[0]) << 9 | self.addr(a[1])]
        if op == "tst":
            need(2)
            return [0x7000 | s | self.num(a[1], 0, 1) << 10 | self.pin(a[0])]
        if op in ("ldi", "ldih"):
            need(2)
            return [0x8000 | s | self.reg(a[0]) << 9 | (0x100 if op == "ldih" else 0)
                    | self.num(a[1], 0, 255)]
        if op == "li":
            need(2)
            r, v = self.reg(a[0]) << 9, self.num(a[1], 0, 65535)
            return [0x8000 | s | r | v & 255] + ([0x8100 | r | v >> 8] if v > 255 else [])
        if op == "delay":           # exact: delay rX, n takes n cycles
            need(2)
            n = self.num(a[1], 2, 65537)
            if n == 257:            # 256 needs a two-word load, so pad 255 instead
                words = self.encode("ldi", [a[0], "255"], sync) + [0]
            else:
                words = self.encode("li", [a[0], str(n - 1 if n < 257 else n - 2)], sync)
            return words + [0x6000 | self.reg(a[0]) << 9 | self.here + len(words)]
        if op in ALU:
            one = op == "par"
            need(1 if one else 2)
            rs = self.reg(a[-1])
            return [0x9000 | s | self.reg(a[0]) << 9 | rs << 7 | ALU[op] << 3]
        if op == "getf":
            need(1)
            return [0x9000 | s | self.reg(a[0]) << 9 | 13 << 3]
        if op == "addi":
            need(2)
            return [0xA000 | s | self.reg(a[0]) << 9 | self.num(a[1], -128, 127) & 255]
        if op == "cmpi":
            need(2)
            return [0xA100 | s | self.reg(a[0]) << 9 | self.num(a[1], 0, 255)]
        if op in ("pull", "push"):
            need(1, 3)
            return [0xB000 | s | self.reg(a[0]) << 9 | (0x100 if op == "push" else 0)
                    | self.options(a[1:], {"hi": 0x80, "nb": 0x40})]
        if op in TIMER:
            need(0 if op == "start" else 1)
            r = self.reg(a[0]) << 9 if a else 0
            return [0xC000 | s | r | TIMER[op] << 7]
        raise AsmError(f"unknown instruction '{op}'")

    # ---- whole program ----
    def assemble(self, text):
        """Return a list of (address, words, line number, source)."""
        lines, aliases = [], {}
        self.names = {"CLK": 50_000_000, **self.defines}
        conds = []                  # one [active, enclosing block active] per open .if
        for no, raw in enumerate(text.splitlines(), 1):
            src = raw.split(";")[0].strip()
            try:
                if m := re.fullmatch(r"\.if\s+(.+)", src):
                    outer = all(c[0] for c in conds)
                    conds.append([outer and evaluate(m[1], self.names) != 0, outer])
                    continue
                if src in (".else", ".endif"):
                    if not conds or src == ".else" and len(conds[-1]) == 3:
                        raise AsmError(f"'{src}' without .if")
                    if src == ".else":
                        conds[-1] = [conds[-1][1] and not conds[-1][0], conds[-1][1], "else"]
                    else:
                        conds.pop()
                    continue
                if not all(c[0] for c in conds):
                    continue
                if m := re.fullmatch(r"\.equ\s+(\w+)\s*[, ]\s*(.+)", src):
                    if m[1] not in self.defines:
                        self.names[m[1]] = evaluate(m[2], self.names)
                    continue
                if m := re.fullmatch(r"\.(pin|reg)\s+(\w+)\s*[, ]\s*(\w+)", src):
                    known = PINS if m[1] == "pin" else ("r0", "r1", "r2", "r3")
                    if m[3] not in known:
                        raise AsmError(f"unknown {m[1]} '{m[3]}'")
                    aliases[m[2]] = m[3]
                    continue
            except AsmError as e:
                raise AsmError(f"line {no}: {e}") from None
            while m := re.match(r"(\w+):\s*", src):
                lines.append((no, "label", m[1], None))
                src = src[m.end():]
            if src:
                lines.append((no, "op", src, raw.strip()))

        if conds:
            raise AsmError(".if without .endif")
        labels = {}
        for no, kind, body, _ in lines:
            if kind == "label":
                if body in labels or body in self.names:
                    raise AsmError(f"line {no}: '{body}' is already defined")
                labels[body] = 0
        # Pass 1 finds label addresses, pass 2 encodes with them.
        for _ in range(2):
            self.names.update(labels)
            before, self.here, out = dict(labels), 0, []
            for no, kind, body, raw in lines:
                if kind == "label":
                    labels[body] = self.here
                    continue
                try:
                    head, _, rest = body.partition(" ")
                    op, _, suffix = head.lower().partition(".")
                    if suffix not in ("", "s"):
                        raise AsmError(f"unknown suffix '.{suffix}'")
                    args = [aliases.get(x.strip(), x.strip()) for x in rest.split(",")] if rest.strip() else []
                    words = self.encode(op, args, suffix == "s")
                except AsmError as e:
                    raise AsmError(f"line {no}: {e}") from None
                out.append((self.here, words, no, raw))
                self.here += len(words)
            if self.here > self.size:
                raise AsmError(f"program needs {self.here} words, memory has {self.size}")
        if labels != before:
            raise AsmError("an instruction's size depends on a label address")
        return out


def assemble(text, defines=None, size=128):
    """Assemble source text to a list of 16-bit words."""
    return [w for _, words, _, _ in Assembler(defines, size).assemble(text) for w in words]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source")
    ap.add_argument("-o", "--output")
    ap.add_argument("-D", dest="defines", action="append", default=[], metavar="NAME=VALUE")
    ap.add_argument("--size", type=int, default=128, help="instruction memory size")
    args = ap.parse_args()
    try:
        defines = {k: int(v, 0) for k, v in (d.split("=", 1) for d in args.defines)}
        with open(args.source) as f:
            listing = Assembler(defines, args.size).assemble(f.read())
    except (AsmError, ValueError) as e:
        sys.exit(f"{args.source}: {e}")
    if args.output:
        with open(args.output, "w") as f:
            f.writelines(f"{w:04x}\n" for _, words, _, _ in listing for w in words)
    else:
        for addr, words, _, raw in listing:
            print(f"{addr:3d}  {' '.join(f'{w:04x}' for w in words):10s} {raw}")
    print(f"{sum(len(w) for _, w, _, _ in listing)} words", file=sys.stderr)


if __name__ == "__main__":
    main()
