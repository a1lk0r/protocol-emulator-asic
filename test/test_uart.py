# SPDX-FileCopyrightText: © 2026 a1lk0r
# SPDX-License-Identifier: Apache-2.0
"""UART programs against an independent peer.

The peer works in real time, not in chip clock cycles, so its edges fall anywhere
relative to the clock and its baud rate can be off, as with a real device.
"""
import random

import cocotb
from cocotb.triggers import ClockCycles, FallingEdge, Timer, with_timeout

import pe_host as h
from pe_host import program
from test import NS, results, setup

NONE, ODD, EVEN = 0, 1, 2
RX_PIN = 3      # ui3


def divider(baud):
    return (50_000_000 + baud // 2) // baud


def frame_bits(byte, parity, bad_parity=False, stop=1):
    bits = [0] + [byte >> i & 1 for i in range(8)]
    if parity:
        ones = bin(byte).count("1")
        bits.append((ones + (parity == ODD)) % 2 ^ bad_parity)
    return bits + [stop]


async def peer_send(host, byte, baud, parity=NONE, **faults):
    for bit in frame_bits(byte, parity, **faults):
        host.set_ui(RX_PIN, bit)
        await Timer(round(1e12 / baud), unit="ps")
    host.set_ui(RX_PIN, 1)


async def peer_receive(dut, n, baud, parity=NONE):
    """Sample the middle of each bit in real time after a start edge."""
    bit_ps, got = 1e12 / baud, []
    while len(got) < n:
        while int(dut.uio_out.value[0]):
            await FallingEdge(dut.clk)
        await Timer(round(bit_ps / 2), unit="ps")
        bits = []
        for _ in range(11 if parity else 10):
            bits.append(int(dut.uio_out.value[0]))
            await Timer(round(bit_ps), unit="ps")
        byte = sum(b << i for i, b in enumerate(bits[1:9]))
        assert bits == frame_bits(byte, parity), f"bad frame {bits}"
        got.append(byte)
        # The loop above ends half a bit into the next frame, or on an idle line.
        assert int(dut.uio_out.value[0]), "the test leaves gaps between bytes"
    return got


async def start_rx(dut, host, baud, parity=NONE, status=1, eng=0):
    host.set_ui(RX_PIN, 1)
    await host.load(program("uart_rx.pasm", BAUD=baud, PARITY=parity, STATUS=status), mask=0, eng=eng)
    await host.start(eng)


@cocotb.test()
async def test_tx(dut):
    rng = random.Random(10)
    host = await setup(dut)
    for baud, parity in ((9600, NONE), (115200, ODD), (115200, EVEN), (921600, NONE), (3_000_000, EVEN)):
        await host.load(program("uart_tx.pasm", BAUD=baud, PARITY=parity), mask=1)
        await host.start()
        await ClockCycles(dut.clk, 30)
        data = [rng.getrandbits(8) for _ in range(2 if baud < 100_000 else 6)]
        for byte in data:
            rx = cocotb.start_soon(peer_receive(dut, 1, baud, parity))
            await host.send([byte])
            assert await with_timeout(rx, 3, "ms") == [byte], f"{baud} baud, parity {parity}"


@cocotb.test()
async def test_rx(dut):
    """Back-to-back frames, with the peer's baud rate off by up to 3 %."""
    rng = random.Random(11)
    host = await setup(dut)
    for baud, parity, error in ((9600, NONE, 0), (115200, NONE, 0.03), (115200, ODD, -0.03),
                                (460800, EVEN, 0.02), (2_000_000, NONE, -0.02), (2_500_000, EVEN, 0)):
        await start_rx(dut, host, baud, parity, status=0)
        # The FIFO holds four bytes, so send that many without reading.
        for _ in range(1 if baud < 100_000 else 4):
            data = [rng.getrandbits(8) for _ in range(2 if baud < 100_000 else 4)]
            for byte in data:
                await peer_send(host, byte, baud * (1 + error), parity)
            assert await results(host, len(data)) == data, f"{baud} baud, parity {parity}, error {error}"
        assert not await host.status() & (h.ST_TXAVAIL | h.ST_LATE)


@cocotb.test()
async def test_rx_errors(dut):
    """Bad parity, bad stop bit, a line break and a glitch; good bytes must still get through."""
    host = await setup(dut)
    baud = 1_000_000
    for parity in (ODD, EVEN):
        await start_rx(dut, host, baud, parity)
        await peer_send(host, 0xA7, baud, parity)
        assert await results(host, 2) == [0xA7, 0]
        await peer_send(host, 0x3C, baud, parity, bad_parity=True)
        assert await results(host, 2) == [0x3C, 2]
        await peer_send(host, 0x51, baud, parity, stop=0)
        await Timer(2, unit="us")
        assert await results(host, 2) == [0x51, 1]
        await peer_send(host, 0x52, baud, parity, stop=0, bad_parity=True)
        await Timer(2, unit="us")
        assert await results(host, 2) == [0x52, 3]
        host.set_ui(RX_PIN, 0)                      # break: one report, not a stream of zeros
        await Timer(40, unit="us")
        host.set_ui(RX_PIN, 1)
        await Timer(2, unit="us")
        assert await results(host, 2) == [0, 3 if parity == ODD else 1]
        host.set_ui(RX_PIN, 0)                      # glitch shorter than half a bit
        await Timer(300, unit="ns")
        host.set_ui(RX_PIN, 1)
        await Timer(12, unit="us")
        assert not await host.status() & h.ST_TXAVAIL
        await peer_send(host, 0xC3, baud, parity)
        assert await results(host, 2) == [0xC3, 0]
    # Without STATUS, bad frames are dropped.
    await start_rx(dut, host, baud, EVEN, status=0)
    await peer_send(host, 0x11, baud, EVEN, bad_parity=True)
    await peer_send(host, 0x22, baud, EVEN)
    await peer_send(host, 0x33, baud, EVEN, stop=0)
    await Timer(2, unit="us")
    await peer_send(host, 0x44, baud, EVEN)
    assert await results(host, 2) == [0x22, 0x44]
    assert not await host.status() & h.ST_TXAVAIL


@cocotb.test()
async def test_loopback(dut):
    """Engine 0 transmits random bytes to engine 1 through an external wire."""
    rng = random.Random(12)
    host = await setup(dut)
    if (await host.read(h.REG, h.ID))[0] & 15 < 2:
        dut._log.info("built with one engine, nothing to check")
        return

    async def wire():
        while True:
            await FallingEdge(dut.clk)
            host.set_ui(RX_PIN, int(dut.uio_out.value[0]))

    for parity in (NONE, ODD, EVEN):
        await host.load(program("uart_tx.pasm", BAUD=2_000_000, PARITY=parity), mask=1, eng=0)
        await start_rx(dut, host, 2_000_000, parity, eng=1)
        await host.start(0)
        await ClockCycles(dut.clk, 30)
        w = cocotb.start_soon(wire())
        data = [rng.getrandbits(8) for _ in range(40)]
        got = []
        for byte in data:
            await host.send([byte], 0)
            got += await results(host, 2, 1)
        w.cancel()
        assert got == [x for b in data for x in (b, 0)]
