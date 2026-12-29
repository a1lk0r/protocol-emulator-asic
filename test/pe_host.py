# SPDX-FileCopyrightText: © 2026 a1lk0r
# SPDX-License-Identifier: Apache-2.0
"""Host-side driver: talks to the chip through its SPI port, as an MCU would."""
import sys
from pathlib import Path

from cocotb.triggers import ClockCycles

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import peasm  # noqa: E402

REG, IMEM, FIFO = 0, 1, 2
CTRL, STATUS, MASK, PC, ID = 0, 1, 2, 4, 5
RUN, FLUSH = 1, 2
ST_RUN, ST_HALT, ST_LATE, ST_RXFULL, ST_TXAVAIL, ST_ILLEGAL, ST_OVF = (1 << i for i in range(7))
ALL = 15


def program(name, **defines):
    return peasm.assemble((ROOT / "programs" / name).read_text(), defines)


class Host:
    def __init__(self, dut, half=6):
        self.dut, self.half, self.ui = dut, half, 0b100

    def _drive(self, bit, val):
        self.ui = self.ui & ~(1 << bit) | val << bit
        self.dut.ui_in.value = self.ui

    def set_ui(self, bit, val):
        assert bit >= 3, "ui[2:0] belong to the host port"
        self._drive(bit, val)

    async def frame(self, data, nread=0):
        """Send bytes, then clock out nread more. Returns the bytes read."""
        self._drive(2, 0)
        await ClockCycles(self.dut.clk, self.half)
        got = []
        for byte in list(data) + [0] * nread:
            value = 0
            for i in range(7, -1, -1):
                self._drive(1, byte >> i & 1)
                await ClockCycles(self.dut.clk, self.half)
                value = value << 1 | int(self.dut.uo_out.value[0])
                self._drive(0, 1)
                await ClockCycles(self.dut.clk, self.half)
                self._drive(0, 0)
            got.append(value)
        await ClockCycles(self.dut.clk, self.half)
        self._drive(2, 1)
        await ClockCycles(self.dut.clk, self.half)
        return got[len(data):]

    async def write(self, space, addr, data, eng=0):
        await self.frame([0x80 | space << 4 | eng, addr, *data])

    async def read(self, space, addr, n=1, eng=0):
        return await self.frame([space << 4 | eng, addr], n)

    async def load(self, words, mask=0xFFFF, eng=0):
        """Stop the engine, load a program, grant it pins. Does not start it."""
        await self.write(REG, CTRL, [FLUSH], eng)
        await self.write(IMEM, 0, [b for w in words for b in (w >> 8, w & 255)], eng)
        await self.write(REG, MASK, [mask & 255, mask >> 8], eng)

    async def start(self, eng=0):
        await self.write(REG, CTRL, [RUN], eng)

    async def stop(self, eng=0):
        await self.write(REG, CTRL, [0], eng)

    async def status(self, eng=0):
        return (await self.read(REG, STATUS, 1, eng))[0]

    async def send(self, data, eng=0):
        await self.write(FIFO, 0, data, eng)

    async def recv(self, n, eng=0):
        return await self.read(FIFO, 0, n, eng)
