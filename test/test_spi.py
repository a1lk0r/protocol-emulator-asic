# SPDX-FileCopyrightText: © 2026 a1lk0r
# SPDX-License-Identifier: Apache-2.0
"""SPI controller program against an independent peripheral, and protocol switching."""
import random

import cocotb
from cocotb.triggers import ClockCycles, FallingEdge

import pe_host as h
from pe_host import program
from test import results, setup
from test_uart import peer_receive, peer_send, start_rx

CS, MOSI, MISO, SCK = range(4)


class Peripheral:
    """An SPI device. It follows the mode's textbook definition and checks timing as it goes."""

    def __init__(self, dut, mode, lsb, half, reply):
        self.dut, self.lsb, self.half = dut, lsb, half
        self.cpol, self.cpha = mode >> 1, mode & 1
        self.replies = [list(x) for x in reply]     # bytes to send, one list per CS low period
        self.reply = []
        self.transfers = []             # bytes received, one list per CS low period
        self.task = cocotb.start_soon(self.run())

    def order(self, byte):
        bits = [byte >> i & 1 for i in range(8)]
        return bits if self.lsb else bits[::-1]

    async def run(self):
        dut, now = self.dut, 0
        pins = int(dut.uio_out.value)
        old = [pins >> i & 1 for i in range(4)]
        assert old[CS] == 1 and old[SCK] == self.cpol, "bus must idle in the right state"
        last_sck = last_mosi = cs_fall = sample_at = -10**9
        cs_rise = -10**9
        out_bits, in_bits = [], []
        drive_next = None               # (cycle, value): the real bit, one cycle after the edge

        def shift_out():
            nonlocal out_bits, drive_next
            if not out_bits:
                out_bits = self.order(self.reply.pop(0)) if self.reply else [0] * 8
            bit = out_bits.pop(0)
            dut.uio_in.value = (1 - bit) << MISO        # wrong until the output settles
            drive_next = (now + 1, bit)

        while True:
            await FallingEdge(dut.clk)
            now += 1
            if drive_next and drive_next[0] == now:
                dut.uio_in.value = drive_next[1] << MISO
                drive_next = None
            pins = int(dut.uio_out.value)
            new = [pins >> i & 1 for i in range(4)]
            if new[MOSI] != old[MOSI]:
                last_mosi = now
                assert now - sample_at >= self.half - 1, "MOSI hold time"
            if new[CS] != old[CS]:
                assert new[SCK] == self.cpol, "CS may only change while SCK is idle"
                if new[CS]:
                    assert now - last_sck >= self.half, "CS hold time"
                    assert not in_bits, "CS rose inside a byte"
                    cs_rise = now
                else:
                    assert now - cs_rise >= self.half, "CS high time"
                    cs_fall = now
                    self.transfers.append([])
                    out_bits = []
                    self.reply = self.replies.pop(0)
                    if not self.cpha:
                        shift_out()
            elif new[SCK] != old[SCK]:
                assert not new[CS], "SCK moved without CS"
                assert now - last_sck >= self.half, "SCK pulse too short"
                assert now - cs_fall >= self.half, "CS setup time"
                last_sck = now
                leading = new[SCK] != self.cpol
                if leading != bool(self.cpha):          # sampling edge
                    assert now - last_mosi >= self.half - 1, "MOSI setup time"
                    sample_at = now
                    in_bits.append(new[MOSI])
                    if len(in_bits) == 8:
                        b = in_bits if self.lsb else in_bits[::-1]
                        self.transfers[-1].append(sum(x << i for i, x in enumerate(b)))
                        in_bits = []
                else:
                    shift_out()
            old = new


async def transfer(host, data):
    """Full duplex: feed bytes and collect replies as the FIFOs allow."""
    await host.send([len(data)])
    got = []
    for byte in data:
        await host.send([byte])
        got += await results(host, 1)
    return got


async def check_spi(dut, host, rng, mode, lsb, half, sizes=(1, 5)):
    dut.uio_in.value = 0
    await host.load(program("spi_controller.pasm", MODE=mode, LSB=lsb, HALF=half), mask=0b1011)
    await host.start()
    await ClockCycles(dut.clk, 20)
    assert int(dut.uio_oe.value) == 0b1011
    sent = [[rng.getrandbits(8) for _ in range(n)] for n in sizes]
    reply = [[rng.getrandbits(8) for _ in range(n)] for n in sizes]
    dev = Peripheral(dut, mode, lsb, half, reply)
    for tx, rx in zip(sent, reply):
        assert await transfer(host, tx) == rx, f"MISO, mode {mode} lsb {lsb} half {half}"
    await ClockCycles(dut.clk, 3 * half + 10)
    if dev.task.done():
        dev.task.result()               # raise what the peripheral found
    dev.task.cancel()
    assert dev.transfers == sent, f"MOSI, mode {mode} lsb {lsb} half {half}"
    await host.stop()


@cocotb.test()
async def test_modes(dut):
    """All four modes, both bit orders, slow and at the fastest supported clock."""
    rng = random.Random(20)
    host = await setup(dut)
    for mode in range(4):
        for lsb in (0, 1):
            for half in (3, 25):
                await check_spi(dut, host, rng, mode, lsb, half)


@cocotb.test()
async def test_dividers_random(dut):
    rng = random.Random(21)
    host = await setup(dut)
    for _ in range(8):
        await check_spi(dut, host, rng, rng.randrange(4), rng.randrange(2), rng.randint(3, 60),
                        sizes=[rng.randint(1, 6) for _ in range(2)])


@cocotb.test()
async def test_slow_host(dut):
    """Queue bytes without reading: SCK must pause, and nothing may be lost."""
    host = await setup(dut)
    await host.load(program("spi_controller.pasm", HALF=3), mask=0b1011)
    await host.start()
    await ClockCycles(dut.clk, 20)
    reply = [0x81, 0x42, 0x24, 0x18, 0xF0, 0x0F, 0x99]
    dev = Peripheral(dut, 0, 0, 3, [reply])
    await host.send([7, 1, 2, 3])
    await ClockCycles(dut.clk, 400)
    await host.send([4, 5, 6, 7])
    await ClockCycles(dut.clk, 1000)
    assert await results(host, 7) == reply
    await ClockCycles(dut.clk, 50)
    assert not dev.task.done()
    dev.task.cancel()
    assert dev.transfers == [[1, 2, 3, 4, 5, 6, 7]]


@cocotb.test()
async def test_programmability(dut):
    """The same chip, never reset, becomes a UART transmitter, SPI controller, UART receiver, and back."""
    rng = random.Random(22)
    host = await setup(dut)
    for _ in range(2):
        await host.load(program("uart_tx.pasm", BAUD=1_000_000), mask=1)
        await host.start()
        await ClockCycles(dut.clk, 30)
        rx = cocotb.start_soon(peer_receive(dut, 1, 1_000_000))
        await host.send([0x96])
        assert await rx == [0x96]
        await check_spi(dut, host, rng, 3, 0, 5)
        await start_rx(dut, host, 1_000_000, status=0)
        await peer_send(host, 0x69, 1_000_000)
        assert await results(host, 1) == [0x69]
        await host.stop()
