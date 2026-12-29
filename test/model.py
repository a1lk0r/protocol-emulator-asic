# SPDX-FileCopyrightText: © 2026 a1lk0r
# SPDX-License-Identifier: Apache-2.0
"""Cycle-accurate reference model of one engine, written from docs/isa.md."""
M = 0xFFFF


class Engine:
    def __init__(self, mem):
        self.mem, self.size = mem, len(mem)
        self.r = [0] * 4
        self.pc = self.link = self.flag = 0
        self.timer = self.period = 0
        self.due = self.synced = self.late = self.halted = self.illegal = 0
        self.out = self.oe = 0

    def state(self):
        return dict(pc=self.pc, r=tuple(self.r), flag=self.flag, link=self.link, timer=self.timer,
                    period=self.period, due=self.due, late=self.late, halted=self.halted,
                    illegal=self.illegal, out=self.out, oe=self.oe)

    def step(self, pins, prev, rx, tx_ready):
        """Advance one cycle. rx is the next host byte or None. Returns (popped, pushed byte)."""
        tick = self.timer == 1
        next_timer = self.period if tick else max(self.timer - 1, 0)
        ticks = self.due + tick             # ticks available this cycle: 0, 1 or 2
        old_due = self.due
        popped, pushed = False, None
        missed = False                      # sets late at the end of the cycle

        def finish():
            if missed:
                self.late = 1
            self.due = int(ticks > 0)       # only one tick can be remembered
            self.timer = next_timer
            return popped, pushed

        if self.halted:
            return finish()
        ir = self.mem[self.pc]
        op, a = ir >> 12, ir & 0x7FF
        waiting_for_tick = ir >> 11 & 1 and not self.synced
        if waiting_for_tick:
            if not ticks:
                return finish()
            missed = bool(old_due)
            ticks -= 1
            self.synced = 1
        d, s, f3, b8 = a >> 9 & 3, a >> 7 & 3, a >> 8 & 7, a >> 8 & 1
        pin, lvl = a & 15, a >> 10 & 1
        v = pins >> pin & 1
        npc = (self.pc + 1) % self.size
        R = self.r

        if op == 4:
            hit = v == lvl and (not a >> 9 & 1 or (prev >> pin & 1) != lvl)
            if not hit:
                # A tick already spent on this instruction's own S bit does not count.
                if not (b8 and ticks and not waiting_for_tick):
                    return finish()
                ticks -= 1
            self.flag = int(not hit)
        elif op == 11:
            ready = tx_ready if b8 else rx is not None
            if not ready and not a >> 6 & 1:
                return finish()
            if a >> 6 & 1:
                self.flag = int(ready)
            if ready and b8:
                pushed = R[d] >> (8 if a >> 7 & 1 else 0) & 255
            elif ready:
                R[d], popped = rx << (8 if a >> 7 & 1 else 0), True
        elif op == 0 and f3 < 2:
            self.halted = f3
        elif op == 1:
            shift = 4 * f3 % 16
            mask, val = (a >> 4 & 15) << shift, (a & 15) << shift
            if lvl:
                self.oe = self.oe & ~mask | val & mask
            else:
                self.out = self.out & ~mask | val & mask
        elif op == 2:
            bit = R[d] >> 15 if b8 else R[d] & 1
            R[d] = R[d] << 1 & M if b8 else R[d] >> 1

            def put(word, p, x):
                return word & ~(1 << p) | x << p
            if a >> 7 & 1:
                self.out, self.oe = put(self.out, pin, 0), put(self.oe, pin, 1 - bit)
            else:
                self.out = put(self.out, pin, bit)
                if a >> 6 & 1:
                    self.out = put(self.out, pin ^ 1, 1 - bit)
        elif op == 3:
            R[d] = (R[d] << 1 & M) | v if b8 else R[d] >> 1 | v << 15
        elif op == 5:
            target = (a & 255) % self.size
            if f3 == 6:
                self.link = npc
            if f3 == 7:
                target = self.link
            if [True, self.flag, not self.flag, rx is None, not tx_ready, self.late, True, True][f3]:
                npc = target
            if f3 == 5:
                self.late = 0
        elif op == 6:
            R[d] = (R[d] - 1) & M
            if R[d]:
                npc = (a & 255) % self.size
        elif op == 7:
            self.flag = int(v == lvl)
        elif op == 8:
            R[d] = (a & 255) << 8 | R[d] & 255 if b8 else a & 255
        elif op == 9 and a >> 3 & 15 < 14:
            x, y, fn = R[d], R[s], a >> 3 & 15
            if fn == 10:
                self.flag = int(x == y)
            elif fn == 11:
                self.flag = int(x < y)
            elif fn == 12:
                self.flag = bin(y).count("1") & 1
            else:
                R[d] = {0: y, 1: x + y, 2: x - y, 3: x & y, 4: x | y, 5: x ^ y, 6: y << 1, 7: y >> 1,
                        8: y << 8 | y >> 8, 9: ~y, 13: self.flag}[fn] & M
        elif op == 10:
            if b8:
                self.flag = int(R[d] == a & 255)
            else:
                R[d] = (R[d] + (a & 127) - (a & 128)) & M
        elif op == 12:
            if s == 0:
                self.period = R[d]
            elif s == 3:
                R[d] = self.timer
            else:
                next_timer, ticks = (R[d] if s == 1 else self.period), 0
        else:
            self.halted = self.illegal = 1
        self.pc, self.synced = npc, 0
        return finish()
