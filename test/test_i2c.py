# SPDX-FileCopyrightText: © 2026 a1lk0r
# SPDX-License-Identifier: Apache-2.0
"""I2C controller program against an independent target on a modelled open-drain bus.

The target is a small memory device. It works only from the levels on the bus and
checks every timing minimum of the I2C specification (UM10204, table 11) as it goes.
"""
import random

import cocotb
from cocotb.triggers import ClockCycles, FallingEdge

import pe_host as h
from pe_host import program
from test import NS, results, setup
from test_spi import check_spi
from test_uart import peer_receive, peer_send, start_rx

SCL, SDA = 2, 3
MASK = 1 << SCL | 1 << SDA
STOP, START, XFER_ACK, XFER_NACK = 0, 1, 2, 3
READ_ONLY = 0xF0        # the target refuses writes from this address on

# Minimum times in ns
SPEC = {
    100_000: dict(low=4700, high=4000, su_sta=4700, hd_sta=4000, su_sto=4000, buf=4700, su_dat=250),
    400_000: dict(low=1300, high=600, su_sta=600, hd_sta=600, su_sto=600, buf=1300, su_dat=100),
    1_000_000: dict(low=500, high=260, su_sta=260, hd_sta=260, su_sto=260, buf=500, su_dat=50),
}


class Target:
    def __init__(self, dut, rate, address=0x50, delay=2, rise=0, stretch=lambda: 0):
        self.dut, self.spec, self.address = dut, SPEC[rate], address
        self.delay, self.rise, self.stretch = delay, rise, stretch
        self.mem = [0] * 256
        self.events = []                # "S", "P" and bytes, as seen on the bus
        self.periods = []               # SCL rise to rise, in cycles
        self.task = cocotb.start_soon(self.run())

    def check(self, name, cycles):
        assert cycles * NS >= self.spec[name], f"{name}: {cycles * NS} ns, minimum {self.spec[name]}"

    async def run(self):
        dut, now = self.dut, 0
        old = [1, 1]                    # SCL, SDA levels on the bus
        released = [10**6, 10**6]       # cycles since each line was last pulled low
        hold_scl = 0                    # cycles left of clock stretching
        sda_low, sda_next = False, None
        scl_rise = scl_fall = sda_edge = started = stopped = -10**9
        mode, following, n, shift, ptr, first = "idle", None, 0, 0, 0, False
        ack_from_controller = 1
        bus_free = True

        while True:
            await FallingEdge(dut.clk)
            now += 1
            oe, out = int(dut.uio_oe.value), int(dut.uio_out.value)
            assert not oe & out & MASK, "an open-drain line was driven high"
            if sda_next and sda_next[0] <= now:
                sda_low, sda_next = sda_next[1], None
            hold_scl = max(hold_scl - 1, 0)

            pulled = [oe >> SCL & 1 or hold_scl > 0, oe >> SDA & 1 or sda_low]
            for i in (0, 1):
                released[i] = 0 if pulled[i] else released[i] + 1
            new = [int(released[i] > self.rise) for i in (0, 1)]
            dut.uio_in.value = new[0] << SCL | new[1] << SDA

            if new[1] != old[1]:
                if old[0] and new[0]:
                    if not new[1]:                      # START
                        self.events.append("S")
                        self.check("su_sta", now - scl_rise)
                        if bus_free:
                            self.check("buf", now - stopped)
                        started, bus_free = now, False
                        mode, n, shift = "addr", -1, 0
                    else:                               # STOP
                        self.events.append("P")
                        self.check("su_sto", now - scl_rise)
                        stopped, bus_free, mode = now, True, "idle"
                else:
                    assert not new[0], "SDA changed together with SCL rising"
                sda_edge = now

            if new[0] and not old[0]:                   # SCL rises: sample
                self.check("low", now - scl_fall)
                self.check("su_dat", now - sda_edge)
                if n > 0:
                    self.periods.append(now - scl_rise)
                scl_rise = now
                if n == 8:
                    ack_from_controller = new[1]
                elif n >= 0:
                    shift = (shift << 1 | new[1]) & 255
                    if n == 7:
                        self.events.append(shift)

            if old[0] and not new[0]:                   # SCL falls: move to the next bit
                if n == -1:
                    self.check("hd_sta", now - started)
                self.check("high", now - scl_rise)
                scl_fall, n = now, n + 1
                low = False
                if n == 9:
                    n = 0
                    if mode == "tx" and following is None and ack_from_controller:
                        mode = "ignore"                 # the controller has had enough
                    if following:
                        mode, following = following, None
                if n == 0 and mode == "tx":
                    byte = self.mem[ptr]
                    ptr = (ptr + 1) % 256
                if mode == "tx" and n < 8:
                    low = not byte >> (7 - n) & 1
                if n == 8 and mode == "addr":
                    if shift >> 1 == self.address:
                        low, first = True, True
                        following = "tx" if shift & 1 else "rx"
                    else:
                        following = "ignore"
                elif n == 8 and mode == "rx":
                    if first:
                        ptr, first, low = shift, False, True
                    elif ptr < READ_ONLY:
                        self.mem[ptr] = shift
                        ptr, low = ptr + 1, True
                    else:
                        following = "ignore"
                sda_next = (now + self.delay, low)
                if mode not in ("idle", "ignore"):
                    s = self.stretch()
                    if s:
                        hold_scl = max(s, self.delay + 20)   # data must be ready before the release
            old = new

    def finish(self):
        """Stop, and raise whatever the target complained about."""
        if self.task.done():
            self.task.result()
        self.task.cancel()


class Bus:
    """What a host library would offer on top of the four commands."""

    def __init__(self, host):
        self.host = host

    async def start(self):
        await self.host.send([START])

    async def stop(self):
        await self.host.send([STOP])

    async def write(self, byte):
        """Returns True if the byte was acknowledged."""
        await self.host.send([XFER_NACK, byte])
        seen, ack = await results(self.host, 2)
        assert seen == byte
        return ack == 0

    async def read(self, last):
        await self.host.send([XFER_NACK if last else XFER_ACK, 0xFF])
        byte, ack = await results(self.host, 2)
        assert ack == int(last)
        return byte

    async def write_mem(self, dev, ptr, data):
        await self.start()
        acks = [await self.write(b) for b in (dev << 1, ptr, *data)]
        await self.stop()
        return acks

    async def read_mem(self, dev, ptr, n):
        await self.start()
        assert await self.write(dev << 1) and await self.write(ptr)
        await self.start()
        assert await self.write(dev << 1 | 1)
        data = [await self.read(i == n - 1) for i in range(n)]
        await self.stop()
        return data


async def begin(dut, host, rate, **target):
    dut.uio_in.value = MASK
    t = Target(dut, rate, **target)
    await host.load(program("i2c_controller.pasm", RATE=rate), mask=MASK)
    await host.start()
    return Bus(host), t


async def settle(dut, rate):
    await ClockCycles(dut.clk, 4 * 50_000_000 // rate)


async def exercise(dut, host, rng, rate, n=3, **target):
    bus, t = await begin(dut, host, rate, **target)
    ptr = rng.randrange(0, READ_ONLY - n)
    data = [rng.getrandbits(8) for _ in range(n)]
    assert all(await bus.write_mem(0x50, ptr, data))
    assert await bus.read_mem(0x50, ptr, n) == data
    await settle(dut, rate)
    t.finish()
    assert t.mem[ptr:ptr + n] == data
    assert t.events == ["S", 0xA0, ptr, *data, "P", "S", 0xA0, ptr, "S", 0xA1, *data, "P"]
    assert int(dut.uio_oe.value) & MASK == 0, "both lines are released after STOP"
    await host.stop()
    return t


@cocotb.test()
async def test_rates(dut):
    """Write, repeated start, read back; the clock must be at the requested rate, never above."""
    rng = random.Random(30)
    host = await setup(dut)
    for rate in SPEC:
        t = await exercise(dut, host, rng, rate)
        nominal = 50_000_000 // rate
        inside = [p for p in t.periods if p < 1.5 * nominal]
        assert len(inside) > 0.8 * len(t.periods)
        assert set(inside) == {nominal}, f"{rate}: SCL periods {set(inside)}, expected {nominal}"


@cocotb.test()
async def test_slow_bus_and_target(dut):
    """Slowest rise time and latest data the specification allows."""
    rng = random.Random(31)
    host = await setup(dut)
    # rise 1000 / 300 / 120 ns; data valid 3450 / 900 / 450 ns after SCL falls, rise included
    await exercise(dut, host, rng, 100_000, n=2, rise=50, delay=120)
    await exercise(dut, host, rng, 400_000, rise=15, delay=30)
    await exercise(dut, host, rng, 1_000_000, rise=6, delay=16)


@cocotb.test()
async def test_clock_stretching(dut):
    """The target stretches random clock pulses, sometimes for many periods."""
    rng = random.Random(32)
    host = await setup(dut)
    for rate in (100_000, 400_000, 1_000_000):
        def stretch(nominal=50_000_000 // rate):
            return rng.choice([0, 0, rng.randint(1, nominal), rng.randint(nominal, 5 * nominal)])
        t = await exercise(dut, host, rng, rate, n=2, delay=5, rise=3, stretch=stretch)
        assert max(t.periods) > 2 * 50_000_000 // rate, "no stretching happened"


@cocotb.test()
async def test_nack(dut):
    host = await setup(dut)
    bus, t = await begin(dut, host, 400_000)
    assert await bus.write_mem(0x51, 0, []) == [False, False], "nobody lives at 0x51"
    assert await bus.write_mem(0x50, READ_ONLY - 1, [1, 2]) == [True, True, True, False]
    # Address probe without data, as a bus scan does.
    found = []
    for a in (0x4F, 0x50, 0x52):
        await bus.start()
        if await bus.write(a << 1):
            found.append(a)
        await bus.stop()
    assert found == [0x50]
    assert await bus.read_mem(0x50, READ_ONLY - 1, 2) == [1, 0]
    await settle(dut, 400_000)
    t.finish()


@cocotb.test()
async def test_three_protocols(dut):
    """One chip, no reset: UART, I2C, SPI, and I2C again."""
    rng = random.Random(33)
    host = await setup(dut)
    await host.load(program("uart_tx.pasm", BAUD=1_000_000), mask=1)
    await host.start()
    await ClockCycles(dut.clk, 30)
    rx = cocotb.start_soon(peer_receive(dut, 1, 1_000_000))
    await host.send([0xE7])
    assert await rx == [0xE7]
    await exercise(dut, host, rng, 1_000_000, n=1)
    await check_spi(dut, host, rng, 1, 0, 4, sizes=(2,))
    await exercise(dut, host, rng, 400_000, n=1)


@cocotb.test()
async def test_two_protocols_at_once(dut):
    """Engine 0 talks I2C while engine 1 receives UART bytes, and neither disturbs the other."""
    rng = random.Random(34)
    host = await setup(dut)
    if (await host.read(h.REG, h.ID))[0] & 15 < 2:
        dut._log.info("built with one engine, nothing to check")
        return
    baud = 57_600
    await start_rx(dut, host, baud, status=0, eng=1)
    sent = [rng.getrandbits(8) for _ in range(4)]

    async def uart_peer():
        for byte in sent:
            await peer_send(host, byte, baud)

    bus, t = await begin(dut, host, 400_000, rise=5, delay=10)
    uart = cocotb.start_soon(uart_peer())
    data = [rng.getrandbits(8) for _ in range(3)]
    assert all(await bus.write_mem(0x50, 0x20, data))
    assert not uart.done(), "both protocols must overlap for this test to mean anything"
    assert await bus.read_mem(0x50, 0x20, 3) == data
    await uart
    await ClockCycles(dut.clk, 300)
    assert await results(host, 4, eng=1) == sent
    await settle(dut, 400_000)
    t.finish()
