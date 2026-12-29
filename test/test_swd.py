# SPDX-FileCopyrightText: © 2026 a1lk0r
# SPDX-License-Identifier: Apache-2.0
"""SWD host program against an independent model of an ARM debug port.

The model follows the ARM Debug Interface specification (ADIv5): it wakes up in JTAG mode,
answers only after the switch sequence, a line reset and an ID read, and has a memory
access port with posted reads. SWD was chosen after the chip was designed.
"""
import random

import cocotb
from cocotb.triggers import ClockCycles, FallingEdge

import pe_host as h
from pe_host import program
from test import results, setup
from test_i2c import exercise
from test_uart import peer_send, start_rx

SWCLK, SWDIO = 4, 5
OK, WAIT, FAULT, NOBODY = 1, 2, 4, 7
IDCODE = 0x2BA01477
DP, AP = 0, 1
ABORT, DPIDR, CTRL, SELECT, RDBUFF = 0x0, 0x0, 0x4, 0x8, 0xC
TAR, DRW = 0x4, 0xC


def parity(x):
    return bin(x).count("1") & 1


class DebugPort:
    def __init__(self, dut, half, delay=1, answer=lambda: OK, flip_parity=lambda: False):
        self.dut, self.half, self.delay = dut, half, delay
        self.answer, self.flip_parity = answer, flip_parity
        self.mem, self.log = {}, []
        self.ctrl = self.select = self.tar = self.rdbuff = 0
        self.sticky = False
        self.task = cocotb.start_soon(self.run())

    # ---- registers ----
    def read(self, ap, addr):
        if not ap:
            return {DPIDR: IDCODE, CTRL: self.ctrl | self.sticky << 5, SELECT: 0, RDBUFF: self.rdbuff}[addr]
        posted, self.rdbuff = self.rdbuff, 0
        if addr == TAR:
            self.rdbuff = self.tar
        elif addr == DRW:
            if self.tar >= 0x1000:
                self.sticky = True
            else:
                self.rdbuff = self.mem.get(self.tar, 0)
                self.tar += 4
        return posted

    def write(self, ap, addr, value):
        if not ap:
            if addr == ABORT and value & 0x1E:
                self.sticky = False
            elif addr == CTRL:
                self.ctrl = value
            elif addr == SELECT:
                self.select = value
        elif addr == TAR:
            self.tar = value
        elif addr == DRW:
            if self.tar >= 0x1000:
                self.sticky = True
            else:
                self.mem[self.tar] = value
                self.tar += 4

    # ---- wire protocol ----
    async def run(self):
        dut, now, old_clk, old_line = self.dut, 0, 1, 1
        edge, line_change = -10**9, -10**9
        drive, pending = None, None         # None: released, else the level
        mode, ones, history, zeros = "jtag", 0, 0, 0
        n, req, value, out_bits, need_id = 0, 0, 0, [], True
        after_transaction = False

        while True:
            await FallingEdge(dut.clk)
            now += 1
            if pending and pending[0] <= now:
                drive, pending = pending[1], None
            oe, out = int(dut.uio_oe.value), int(dut.uio_out.value)
            host_drives = oe >> SWDIO & 1
            assert not (host_drives and drive is not None), "both ends drive SWDIO"
            line = out >> SWDIO & 1 if host_drives else 1 if drive is None else drive
            dut.uio_in.value = line << SWDIO
            clk = out >> SWCLK & 1 if oe >> SWCLK & 1 else 1
            if line != old_line:
                line_change, old_line = now, line
            if clk == old_clk:
                continue
            old_clk = clk
            assert now - edge >= self.half, f"SWCLK pulse of {now - edge} cycles"
            if not clk:
                if after_transaction and now - edge > max(4 * self.half, 40):    # waiting, not computing
                    assert zeros >= 8, "the clock stopped without 8 idle cycles"
                edge = now
                continue
            edge = now

            # ---- rising edge: sample the line, then maybe drive the next bit ----
            if host_drives:
                assert now - line_change >= self.half - 2, "SWDIO setup time"
            zeros = 0 if line else zeros + 1
            history = history >> 1 | line << 15
            ones = ones + 1 if line and host_drives else 0
            if ones >= 50 and mode != "jtag":
                mode, need_id, after_transaction = "reset", True, False
            next_drive = None

            if mode == "jtag":
                if history == 0xE79E:
                    mode, ones = "lost", 0
            elif mode == "reset":
                if not line:
                    mode = "idle"
            elif mode == "idle":
                if line:
                    assert zeros == 0 and host_drives, "a request must be driven"
                    mode, n, req = "request", 1, 1
                    after_transaction = False
            elif mode == "request":
                req |= line << n
                n += 1
                if n == 8:
                    ap, rnw, addr = req >> 1 & 1, req >> 2 & 1, (req >> 3 & 3) << 2
                    good = req >> 7 and not req >> 6 & 1 and parity(req >> 1 & 15) == req >> 5 & 1
                    if not good or need_id and (ap or not rnw or addr != DPIDR):
                        mode = "lost"
                    else:
                        need_id = False
                        free = not ap and (rnw and addr in (DPIDR, CTRL) or not rnw and addr == ABORT)
                        ack = OK if free else FAULT if self.sticky else self.answer()
                        self.log.append((ap, rnw, addr, ack))
                        out_bits = [ack >> i & 1 for i in range(3)]
                        if ack == OK and rnw:
                            value = self.read(ap, addr)
                            out_bits += [value >> i & 1 for i in range(32)]
                            out_bits.append(parity(value) ^ self.flip_parity())
                        mode, n = "answer", 0
            elif mode == "answer":
                assert not host_drives, "the host must release SWDIO for the answer"
                if out_bits:
                    next_drive = out_bits.pop(0)
                elif ack == OK and not rnw:
                    mode, n, value = "write turnaround", 0, 0
                else:
                    mode = "turnaround"
            elif mode == "turnaround":
                assert not host_drives, "missing turnaround"
                mode, after_transaction = "idle", True
            elif mode == "write turnaround":
                assert not host_drives, "missing turnaround"
                mode = "write"
            elif mode == "write":
                assert host_drives, "write data must be driven"
                if n < 32:
                    value |= line << n
                else:
                    assert line == parity(value), "write data parity"
                    self.write(ap, addr, value)
                    mode, after_transaction = "idle", True
                n += 1
            if next_drive is not None or drive is not None or pending:
                pending = (now + self.delay, next_drive)

    def finish(self):
        if self.task.done():
            self.task.result()
        self.task.cancel()


class Probe:
    """What a debugger's driver would do with the engine."""

    def __init__(self, host, eng=0):
        self.host, self.eng = host, eng

    async def send(self, data):
        for byte in data:
            while await self.host.status(self.eng) & h.ST_RXFULL:
                pass
            await self.host.send([byte], self.eng)

    async def connect(self):
        ones = [0xFF] * 7
        seq = ones + [0x9E, 0xE7] + ones + [0x00]
        await self.send([len(seq), *seq])

    @staticmethod
    def request(ap, rnw, addr):
        bits = ap | rnw << 1 | (addr >> 2) << 2
        return 0x81 | bits << 1 | parity(bits) << 5

    async def read_raw(self, ap, addr):
        await self.send([self.request(ap, 1, addr)])
        ack = (await results(self.host, 1, self.eng))[0]
        if ack != OK:
            return ack, None, None
        data = await results(self.host, 5, self.eng)
        return ack, int.from_bytes(bytes(data[:4]), "little"), data[4]

    async def write_raw(self, ap, addr, value):
        await self.send([self.request(ap, 0, addr), *value.to_bytes(4, "little")])
        return (await results(self.host, 1, self.eng))[0]

    async def read(self, ap, addr):
        while (r := await self.read_raw(ap, addr))[0] == WAIT:
            pass
        assert r[0] == OK and r[2] == 0, r
        return r[1]

    async def write(self, ap, addr, value):
        while (ack := await self.write_raw(ap, addr, value)) == WAIT:
            pass
        assert ack == OK, ack

    async def write_mem(self, addr, words):
        await self.write(AP, TAR, addr)
        for w in words:
            await self.write(AP, DRW, w)

    async def read_mem(self, addr, n):
        await self.write(AP, TAR, addr)
        await self.read(AP, DRW)                # posted: the first result comes with the next read
        return [await self.read(AP, DRW) for _ in range(n - 1)] + [await self.read(DP, RDBUFF)]


async def begin(dut, host, half, eng=0, **target):
    dut.uio_in.value = 1 << SWDIO
    await host.load(program("swd_host.pasm", HALF=half), mask=1 << SWCLK | 1 << SWDIO, eng=eng)
    await host.start(eng)
    await ClockCycles(dut.clk, 20)
    return Probe(host, eng), DebugPort(dut, half, **target)


@cocotb.test()
async def test_connect(dut):
    """Switch from JTAG, reset the line, read the ID: slow, 5 MHz, and the fastest clock."""
    host = await setup(dut)
    for half, delay in ((25, 40), (5, 6), (3, 2)):
        probe, port = await begin(dut, host, half, delay=delay)
        assert (await probe.read_raw(DP, DPIDR))[0] == NOBODY, "still in JTAG mode"
        await probe.connect()
        assert await probe.read(DP, DPIDR) == IDCODE
        await ClockCycles(dut.clk, 20 * half)
        port.finish()
        await host.stop()


@cocotb.test()
async def test_memory(dut):
    """Write and read back target memory through the access port."""
    rng = random.Random(40)
    host = await setup(dut)
    probe, port = await begin(dut, host, 4, delay=3)
    await probe.connect()
    assert await probe.read(DP, DPIDR) == IDCODE
    await probe.write(DP, CTRL, 0x50000000)
    assert await probe.read(DP, CTRL) == 0x50000000
    words = [0, 0xFFFFFFFF, 1, 0x80000000] + [rng.getrandbits(32) for _ in range(6)]
    await probe.write_mem(0x100, words)
    assert [port.mem[0x100 + 4 * i] for i in range(len(words))] == words
    assert await probe.read_mem(0x100, len(words)) == words
    await ClockCycles(dut.clk, 200)
    port.finish()


@cocotb.test()
async def test_wait_and_fault(dut):
    """Random WAITs are retried; a FAULT is reported, cleared, and leaves both sides in step."""
    rng = random.Random(41)
    host = await setup(dut)
    probe, port = await begin(dut, host, 4, answer=lambda: rng.choice([OK, OK, WAIT]))
    await probe.connect()
    await probe.read(DP, DPIDR)
    words = [rng.getrandbits(32) for _ in range(5)]
    await probe.write_mem(0x20, words)
    assert await probe.read_mem(0x20, 5) == words
    for rnw in (0, 1):
        assert (rnw, WAIT) in {(r, a) for _, r, _, a in port.log}, "no WAIT was tested"

    await probe.write(AP, TAR, 0x2000)                  # outside the memory
    await probe.write(AP, DRW, 0x12345678)
    assert await probe.write_raw(AP, TAR, 0) == FAULT
    assert (await probe.read_raw(AP, DRW))[0] == FAULT
    assert await probe.read(DP, CTRL) >> 5 & 1
    await probe.write(DP, ABORT, 0x1E)
    assert await probe.read_mem(0x20, 5) == words
    await ClockCycles(dut.clk, 200)
    port.finish()


@cocotb.test()
async def test_parity_error(dut):
    rng = random.Random(42)
    flips = []

    def flip():
        flips.append(rng.random() < 0.5)
        return flips[-1]

    host = await setup(dut)
    probe, port = await begin(dut, host, 3, flip_parity=flip)
    await probe.connect()
    for _ in range(12):
        assert await probe.read_raw(DP, DPIDR) == (OK, IDCODE, int(flips[-1]))
    assert set(flips) == {True, False}
    port.finish()


@cocotb.test()
async def test_unplanned_protocol(dut):
    """I2C, then SWD on the same chip without a reset; with two engines, UART runs meanwhile."""
    rng = random.Random(43)
    host = await setup(dut)
    await exercise(dut, host, rng, 1_000_000, n=1)
    both = (await host.read(h.REG, h.ID))[0] & 15 > 1
    baud, sent = 115_200, [rng.getrandbits(8) for _ in range(4)]
    if both:
        await start_rx(dut, host, baud, status=0, eng=1)
    probe, port = await begin(dut, host, 5)

    async def uart_peer():
        for byte in sent:
            await peer_send(host, byte, baud)

    uart = cocotb.start_soon(uart_peer())
    await probe.connect()
    assert await probe.read(DP, DPIDR) == IDCODE
    assert not uart.done(), "both protocols must overlap for this test to mean anything"
    words = [rng.getrandbits(32) for _ in range(2)]
    await probe.write_mem(0x40, words)
    assert await probe.read_mem(0x40, 2) == words
    await uart
    await ClockCycles(dut.clk, 600)
    port.finish()
    if both:
        assert await results(host, 4, eng=1) == sent
