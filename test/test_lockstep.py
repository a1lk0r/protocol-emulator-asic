# SPDX-FileCopyrightText: © 2026 a1lk0r
# SPDX-License-Identifier: Apache-2.0
"""Constrained-random programs, compared with the reference model on every clock cycle."""
import os
import random
from collections import Counter

import cocotb
from cocotb.triggers import FallingEdge

import pe_host as h
from model import Engine
from test import setup

PROGRAMS = int(os.environ.get("LOCKSTEP_PROGRAMS", 300))
CYCLES = int(os.environ.get("LOCKSTEP_CYCLES", 400))
SEED = int(os.environ.get("LOCKSTEP_SEED", 1))


def random_program(rng):
    """Random words, biased so that programs keep running and timers stay short."""
    # Start with a short timer period so that S instructions and timeouts make progress.
    words = [0x8000 | rng.randint(1, 12), 0xC000, 0xC100]
    while len(words) < 128:
        op = rng.choice([0, 1, 2, 3, 4, 4, 5, 5, 6, 7, 8, 9, 9, 10, 11, 11, 12, 12])
        w = op << 12 | rng.getrandbits(11) | (rng.random() < 0.3) << 11
        if op == 0:
            w &= 0xF8FF
        if op == 4 and rng.random() < 0.7:
            w |= 0x100              # usually allow the wait to time out
        if op == 9 and w >> 4 & 7 == 7:
            w &= ~0x40
        if op == 8 and rng.random() < 0.7:
            w &= 0xFE0F             # small constants
        if rng.random() < 0.01:
            w = rng.getrandbits(16)
        words.append(w)
    return words


@cocotb.test()
async def test_lockstep(dut):
    rng = random.Random(SEED)
    host = await setup(dut)
    top = dut.user_project
    eng = top.eng[0]
    core = eng.core
    seen = Counter()
    total = 0
    for n in range(PROGRAMS):
        words = random_program(rng)
        # Loading over SPI is covered by test.py; writing the memory directly saves most of the time.
        await host.write(h.REG, h.CTRL, [h.FLUSH])
        for i, w in enumerate(words):
            eng.imem.mem[i].value = w
        await host.send([rng.getrandbits(8) for _ in range(rng.randint(0, 4))])
        await FallingEdge(dut.clk)
        # Start from inside so that the comparison sees the very first cycle.
        eng.run.value = 1
        while not int(core.active.value):
            await FallingEdge(dut.clk)
        model = Engine(words)
        for cycle in range(CYCLES):
            got = dict(
                pc=int(core.pc.value), r=tuple(int(core.r[i].value) for i in range(4)),
                flag=int(core.flag.value), link=int(core.link.value), timer=int(core.timer.value),
                period=int(core.period.value), due=int(core.due.value), late=int(core.late.value),
                halted=int(core.halted.value), illegal=int(core.illegal.value),
                out=int(core.pin_out.value), oe=int(core.pin_oe.value))
            want = model.state()
            assert got == want, (f"program {n} cycle {cycle}, last ir {words[model.pc]:04x}: "
                                 + ", ".join(f"{k} rtl={got[k]} model={want[k]}" for k in got if got[k] != want[k]))
            if model.halted and cycle > 20:
                break
            rx = int(core.rx_data.value) if int(core.rx_valid.value) else None
            before = model.pc
            popped, pushed = model.step(int(core.pins.value), int(core.pins_prev.value), rx,
                                        int(core.tx_ready.value))
            assert int(core.rx_pop.value) == popped
            assert int(core.tx_push.value) == (pushed is not None)
            if pushed is not None:
                assert int(core.tx_data.value) == pushed
            if model.pc != before:
                seen[words[before] >> 12] += 1
            total += 1
            if rng.random() < 0.2:
                dut.uio_in.value = rng.getrandbits(8)
                host.set_ui(rng.randint(3, 7), rng.getrandbits(1))
            await FallingEdge(dut.clk)
        await host.stop()
    dut._log.info(f"{PROGRAMS} programs, {total} cycles compared, opcodes run: {dict(sorted(seen.items()))}")
    assert all(seen[op] for op in range(13)), "every opcode must have been exercised"
