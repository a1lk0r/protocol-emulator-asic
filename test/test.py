# SPDX-FileCopyrightText: © 2026 a1lk0r
# SPDX-License-Identifier: Apache-2.0
"""Pin-level tests. They use only the chip's pins, so they also run on the gate-level netlist."""
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, with_timeout

import pe_host as h
from peasm import assemble
from pe_host import Host, program

NS = 20     # 50 MHz


async def setup(dut, half=6):
    cocotb.start_soon(Clock(dut.clk, NS, unit="ns").start())
    host = Host(dut, half)
    dut.ena.value = 1
    dut.uio_in.value = 0
    dut.ui_in.value = host.ui
    await reset(dut)
    return host


async def reset(dut, cycles=10):
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, cycles)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 5)


async def run_asm(host, src, eng=0, mask=0xFFFF, **defines):
    await host.load(assemble(src, defines), mask, eng)
    await host.start(eng)


async def results(host, n, eng=0):
    """Read n bytes, checking each is really there."""
    out = []
    for _ in range(n):
        for _ in range(50):
            if await host.status(eng) & h.ST_TXAVAIL:
                break
        else:
            raise AssertionError(f"engine sent only {out}")
        out += await host.recv(1, eng)
    return out


async def pin_edges(dut, pin, count):
    """Cycle numbers of the next `count` changes of uio_out[pin], sampled mid-cycle."""
    edges, last, cycle = [], int(dut.uio_out.value[pin]), 0
    while len(edges) < count:
        await FallingEdge(dut.clk)
        cycle += 1
        now = int(dut.uio_out.value[pin])
        if now != last:
            edges.append(cycle)
            last = now
        assert cycle < 200_000, "pin stopped toggling"
    return edges


@cocotb.test()
async def test_reset_state(dut):
    host = await setup(dut)
    assert dut.uio_oe.value == 0
    assert dut.uo_out.value == 0
    ident = (await host.read(h.REG, h.ID))[0]
    assert ident >> 4 == 1 and ident & 15 >= 1
    assert await host.status() == 0


@cocotb.test()
async def test_memory_readback(dut):
    """Every word of instruction memory holds its own value; also at the fastest supported SCK."""
    rng = random.Random(1)
    host = await setup(dut, half=5)
    words = [rng.getrandbits(16) for _ in range(128)]
    await host.load(words)
    raw = await host.read(h.IMEM, 0, 256)
    assert [raw[i] << 8 | raw[i + 1] for i in range(0, 256, 2)] == words
    # Writes to a running engine must not touch its program.
    await host.write(h.IMEM, 0, [0, 0])
    await host.write(h.IMEM, 0, [0x50, 0x00])
    await host.start()
    await host.write(h.IMEM, 0, [0xFF, 0xFF])
    await host.stop()
    assert await host.read(h.IMEM, 0, 2) == [0x50, 0x00]


@cocotb.test()
async def test_square_wave(dut):
    """Phase 1 acceptance: load a small program and get an exact square wave."""
    host = await setup(dut)
    for half in (3, 25, 300):
        await host.load(program("square.pasm", HALF=half), mask=1)
        await host.start()
        e = await pin_edges(dut, 0, 9)
        assert {b - a for a, b in zip(e, e[1:])} == {half}
        assert dut.uio_oe.value == 1
        assert not await host.status() & h.ST_LATE


@cocotb.test()
async def test_uart_tx(dut):
    """An independent receiver decodes random bytes and checks the width of every bit."""
    rng = random.Random(2)
    host = await setup(dut)
    for baud in (115200, 1_000_000, 5_000_000):
        bit = (50_000_000 + baud // 2) // baud
        await host.load(program("uart_tx.pasm", BAUD=baud), mask=1)
        await host.start()
        await ClockCycles(dut.clk, 30)
        assert dut.uio_out.value[0] == 1, "line must idle high"
        data = [0x55, 0x00, 0xFF] + [rng.getrandbits(8) for _ in range(5)]

        async def receive():
            got = []
            for _ in data:
                while int(dut.uio_out.value[0]):
                    await FallingEdge(dut.clk)
                samples = []
                for _ in range(10 * bit):
                    samples.append(int(dut.uio_out.value[0]))
                    await FallingEdge(dut.clk)
                cells = [samples[i * bit:(i + 1) * bit] for i in range(10)]
                assert all(len(set(c)) == 1 for c in cells), "a bit is not exactly one period wide"
                assert cells[0][0] == 0 and cells[9][0] == 1, "framing"
                got.append(sum(c[0] << i for i, c in enumerate(cells[1:9])))
            return got

        await FallingEdge(dut.clk)
        rx = cocotb.start_soon(receive())
        await ClockCycles(dut.clk, 5 * bit)     # idling is not a missed deadline
        for b in data:
            while await host.status() & h.ST_RXFULL:
                pass
            await host.send([b])
        assert await with_timeout(rx, 5, "ms") == data
        assert not await host.status() & h.ST_LATE


@cocotb.test()
async def test_alu_and_flags(dut):
    host = await setup(dut)
    await run_asm(host, """
        li r0, 0x1234
        li r1, 0x0F0F
        mov r2, r0
        add r2, r1          ; 2143
        push r2, hi
        push r2
        mov r2, r0
        sub r2, r1          ; 0325
        push r2, hi
        push r2
        mov r2, r0
        and r2, r1          ; 0204
        push r2, hi
        push r2
        mov r2, r0
        or r2, r1           ; 1f3f
        push r2, hi
        push r2
        mov r2, r0
        xor r2, r1          ; 1d3b
        push r2, hi
        push r2
        shl r2, r0          ; 2468
        push r2, hi
        push r2
        shr r2, r0          ; 091a
        push r2, hi
        push r2
        swap r2, r0         ; 3412
        push r2, hi
        push r2
        not r2, r0          ; edcb
        push r2, hi
        push r2
        par r0              ; 5 ones
        getf r2
        push r2
        cmplt r1, r0
        getf r2
        push r2
        cmpeq r0, r0
        getf r2
        push r2
        ldi r2, 5
        addi r2, -6
        push r2, hi
        push r2
        halt
    """)
    want = bytes.fromhex("2143032502041f3f1d3b2468091a3412edcb010101ffff")
    assert bytes(await results(host, len(want))) == want
    assert await host.status() == h.ST_RUN | h.ST_HALT


@cocotb.test()
async def test_calls_and_loops(dut):
    host = await setup(dut)
    await run_asm(host, """
        ldi r0, 0
        ldi r1, 5
    a:  call inc
        djnz r1, a
        push r0
        halt
    inc: addi r0, 3
        ret
    """)
    assert await results(host, 1) == [15]


@cocotb.test()
async def test_wait_and_timeout(dut):
    host = await setup(dut)
    # Level wait, edge wait, then a wait that times out after 100 cycles.
    await run_asm(host, """
        drv uio0
        wait uio1, 1
        set uio0
        edge uio1, 1
        clr uio0
        li r0, 100
        phase r0
        set uio0
        wait uio2, 1, tmo
        clr uio0
        getf r1
        push r1
        halt
    """, mask=1)
    await ClockCycles(dut.clk, 50)
    assert dut.uio_out.value[0] == 0
    dut.uio_in.value = 2
    await ClockCycles(dut.clk, 20)
    assert dut.uio_out.value[0] == 1, "level seen"
    await ClockCycles(dut.clk, 50)
    assert dut.uio_out.value[0] == 1, "a steady high is not an edge"
    dut.uio_in.value = 0
    await ClockCycles(dut.clk, 20)
    dut.uio_in.value = 2
    e = await pin_edges(dut, 0, 3)
    # set runs 1 cycle after phase, clr runs 1 cycle after the timeout at +100
    assert e[2] - e[1] == 100
    assert await results(host, 1) == [1]


@cocotb.test()
async def test_shift_in_and_open_drain(dut):
    host = await setup(dut)
    await run_asm(host, """
        ldi r1, 8
    b:  edge uio1, 1
        in r0, uio0, msb
        djnz r1, b
        push r0
        ldi r2, 0b01        ; open drain: release, then pull low
        out uio4, r2, od
        nop
        out uio4, r2, od
        ldi r2, 1
        out uio2, r2, diff
        drv uio2, uio3
        halt
    """)
    for i in range(7, -1, -1):
        bit = 0xA6 >> i & 1
        dut.uio_in.value = bit
        await ClockCycles(dut.clk, 6)
        dut.uio_in.value = bit | 2
        await ClockCycles(dut.clk, 6)
    assert await results(host, 1) == [0xA6]
    assert int(dut.uio_oe.value) == 0b0001_1100
    assert int(dut.uio_out.value) & 0b1_1100 == 0b0_0100


@cocotb.test()
async def test_fifo_limits(dut):
    host = await setup(dut)
    await host.load(assemble("wait uio0, 1\nx: pull r0\naddi r0, 1\npush r0\njmp x"))
    await host.start()
    await host.send([1, 2, 3, 4])
    assert await host.status() & h.ST_RXFULL and not await host.status() & h.ST_OVF
    await host.send([5])
    assert await host.status() & h.ST_OVF
    dut.uio_in.value = 1
    assert await results(host, 4) == [2, 3, 4, 5], "the overflowing byte is dropped"
    assert not await host.status() & h.ST_TXAVAIL
    await host.write(h.REG, h.CTRL, [h.FLUSH])
    assert await host.status() == 0


@cocotb.test()
async def test_fifo_read_while_filling(dut):
    """The host reads on without checking the status, so many reads find the FIFO empty. Those give 0.
    A byte that arrives during such a read must wait for the next one."""
    host = await setup(dut)
    # A byte every 131 cycles against 96 cycles per read: arrivals fall all over the read.
    await run_asm(host, """
        ldi r0, 1
        li r1, 131
        period r1
        start
        ldi r2, 24
    x:  push.s r0
        addi r0, 1
        djnz r2, x
        halt
    """, mask=0)
    got = await host.recv(40)
    assert 0 in got, "no read found the FIFO empty"
    assert [b for b in got if b] == list(range(1, 25))


@cocotb.test()
async def test_late_and_illegal(dut):
    host = await setup(dut)
    await run_asm(host, "ldi r0, 4\nperiod r0\nstart\ndelay r1, 20\nnop.s\nhalt")
    assert await host.status() == h.ST_RUN | h.ST_HALT | h.ST_LATE
    # A miss in the very cycle that JLATE clears the flag must still be recorded.
    await run_asm(host, "ldi r0, 2\nphase r0\nnop\nnop\nnop\njlate.s x\nhalt\nx: halt")
    assert await host.status() & h.ST_LATE
    await host.load([0xF000])
    await host.start()
    assert await host.status() == h.ST_RUN | h.ST_HALT | h.ST_ILLEGAL


@cocotb.test()
async def test_pin_mask(dut):
    host = await setup(dut)
    await run_asm(host, "pins 0, 15, 15\npins 1, 15, 15\npins 2, 15, 15\npins 3, 15, 15\n"
                        "dirs 0, 15, 15\ndirs 1, 15, 15\nhalt", mask=0xA0A5)
    await ClockCycles(dut.clk, 20)
    assert int(dut.uio_out.value) == 0xA5 and int(dut.uio_oe.value) == 0xA5
    assert int(dut.uo_out.value) & 0xFE == 0xA0
    await host.stop()
    assert int(dut.uio_oe.value) == 0, "stopping releases every pin"


@cocotb.test()
async def test_reset_and_reload(dut):
    """Reset at random moments, including mid-frame, then load a different program."""
    rng = random.Random(3)
    host = await setup(dut)
    for i in range(6):
        await host.load(program("uart_tx.pasm", BAUD=1_000_000))
        await host.start()
        await host.send([0x5A])
        busy = cocotb.start_soon(host.send([1, 2, 3]))
        await ClockCycles(dut.clk, rng.randint(1, 400))
        busy.cancel()
        dut.rst_n.value = 0
        await ClockCycles(dut.clk, 2)
        assert int(dut.uio_oe.value) == 0
        host.ui = 0b100
        dut.ui_in.value = host.ui
        await reset(dut, rng.randint(2, 10))
        assert await host.status() == 0
        await run_asm(host, f"ldi r0, {i + 40}\npush r0\nhalt")
        assert await results(host, 1) == [i + 40]


@cocotb.test()
async def test_two_engines(dut):
    """Two engines run different programs at once, started by one broadcast write."""
    host = await setup(dut)
    if (await host.read(h.REG, h.ID))[0] & 15 < 2:
        dut._log.info("built with one engine, nothing to check")
        return
    await host.load(program("square.pasm", HALF=7), mask=0x0001, eng=0)
    await host.load(assemble("drv uio1\nli r0, 11\nperiod r0\nstart\nx: set.s uio1\nclr.s uio1\njmp x"),
                    mask=0x0002, eng=1)
    await host.start(h.ALL)
    a = cocotb.start_soon(pin_edges(dut, 0, 20))
    b = await pin_edges(dut, 1, 20)
    a = await a
    assert {y - x for x, y in zip(a, a[1:])} == {7}
    assert {y - x for x, y in zip(b, b[1:])} == {11}
    await host.stop(0)
    assert await host.status(0) == 0 and await host.status(1) == h.ST_RUN
