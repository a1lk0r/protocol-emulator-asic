# Architecture and instruction set

The chip holds two identical **engines** behind one SPI host port. They run independent programs,
so it can speak two protocols at once. The number is a parameter of the RTL (`ENGINES`). An engine is a small
processor whose instructions read pins, drive pins and keep time. A protocol is a program; nothing
in the hardware is specific to UART, SPI, I2C or SWD.

## Timing model

- Every instruction takes exactly **one clock cycle**, jumps included, unless it stalls.
- Each engine has a 16-bit down-counting **timer**. It produces a *tick* every `period` cycles.
- Any instruction can carry the suffix **`.s`**. It then executes on the next tick.

So a program states *when* a pin changes, not how many instructions fit in between. Branches of
different lengths do not shift later edges, and errors do not add up.

If a tick passes while the program is busy, it is remembered (one only) and the next `.s`
instruction runs at once. That instruction missed its deadline, so the sticky **late** flag is set.

Output pins change one cycle after the instruction executes. Input pins pass a two-flop
synchroniser, so a program sees a pin two to three cycles after it changes.

## Registers

| Name | Width | Purpose |
|---|---|---|
| `r0`-`r3` | 16 | General use, shifting, counting |
| `F` | 1 | Result of tests, compares, waits and non-blocking FIFO access |
| `period`, timer | 16 | Tick generation; 0 means stopped |
| link | 7 | Return address, one level |

All are 0 when a program starts. Program memory is 128 instructions of 16 bits.

## Pins

| Number | Input | Output |
|---|---|---|
| 0-7 | `uio0`-`uio7` | `uio0`-`uio7`, with output enable |
| 8 | `ui0` (host SCK) | not available (host MISO) |
| 9-10 | `ui1`-`ui2` (host) | `uo1`-`uo2` |
| 11-15 | `ui3`-`ui7` | `uo3`-`uo7` |

An engine can read every pin but can only drive the pins enabled in its pin mask. Outputs of
several engines are combined with OR.

## Instructions

Bits 15:12 are the opcode and bit 11 is `S`. `d` and `s` are register numbers, `p` is a pin.

| Assembly | Encoding (bits 15:0) | Effect |
|---|---|---|
| `nop` | `0000 S 000 00000000` | |
| `halt` | `0000 S 001 00000000` | Stop; pins keep their state |
| `pins g, mask, val` | `0001 S 0gg mmmm vvvv` | Write outputs in pin group `g` (pins 4g to 4g+3) where mask is 1 |
| `dirs g, mask, val` | `0001 S 1gg mmmm vvvv` | Same for output enables |
| `out p, rd [,msb] [,od\|diff]` | `0010 S dd M O D 00 pppp` | Shift one bit out |
| `in rd, p [,msb]` | `0011 S dd M 0000 pppp` | Shift one bit in |
| `wait p, v [,tmo]` | `0100 S v 0 T 0000 pppp` | Stall until the pin has level `v` |
| `edge p, v [,tmo]` | `0100 S v 1 T 0000 pppp` | Stall until the pin changes to `v` |
| `jmp a` and others | `0101 S ccc aaaaaaaa` | See the conditions below |
| `djnz rd, a` | `0110 S dd 0 aaaaaaaa` | Decrement, jump if the result is not 0 |
| `tst p, v` | `0111 S v 000000 pppp` | F = (pin == v) |
| `ldi rd, n` | `1000 S dd 0 nnnnnnnn` | rd = n |
| `ldih rd, n` | `1000 S dd 1 nnnnnnnn` | High byte of rd = n |
| ALU `rd, rs` | `1001 S dd ss ffff 000` | See below |
| `addi rd, n` | `1010 S dd 0 nnnnnnnn` | rd += n, from -128 to 127 |
| `cmpi rd, n` | `1010 S dd 1 nnnnnnnn` | F = (rd == n) |
| `pull rd [,hi] [,nb]` | `1011 S dd 0 H N 000000` | Take a byte from the host |
| `push rd [,hi] [,nb]` | `1011 S dd 1 H N 000000` | Send a byte to the host |
| `period rd` | `1100 S dd 00 0000000` | Set the period; the running count is not changed |
| `phase rd` | `1100 S dd 01 0000000` | Next tick in exactly rd cycles; forget a remembered tick |
| `start` | `1100 S 00 10 0000000` | Same as `phase` with the period |
| `rdtimer rd` | `1100 S dd 11 0000000` | rd = cycles left until the tick |

Opcodes 13-15 and unused `0000` and ALU functions are illegal: the engine halts and sets *illegal*.

**Jump conditions** `ccc`: 0 `jmp`; 1 `jf` (F set); 2 `jnf` (F clear); 3 `jempty` (no byte from
the host); 4 `jfull` (no room to send); 5 `jlate` (late flag set; also clears it); 6 `call`; 7 `ret`.

**ALU functions** `ffff`: 0 `mov`, 1 `add`, 2 `sub`, 3 `and`, 4 `or`, 5 `xor`, 6 `shl` and 7 `shr`
(rd = rs shifted by one), 8 `swap` (swap bytes), 9 `not`, 10 `cmpeq` (F), 11 `cmplt` (F, unsigned),
12 `par rs` (F = 1 if rs has an odd number of ones), 13 `getf rd`.

Details:

- **Shifting.** The default is LSB first: `out` sends bit 0, `in` enters at bit 15. With `msb`,
  `out` sends bit 15 and `in` enters at bit 0. Use `hi` on `pull` and `push` to reach the matching byte.
- **`od`** is open drain: 0 drives the pin low, 1 releases it. **`diff`** also drives the
  neighbouring pin (number XOR 1) with the opposite value in the same cycle.
- **`tmo`** gives up at the next tick. `wait` and `edge` set F to 1 on a timeout and 0 otherwise.
  A tick remembered from earlier counts: unless the condition already holds, the wait then gives up at
  once, without setting *late*. Run `phase` or `start` first to get the full time.
- **`nb`** never stalls; F tells whether a byte moved.
- With `.s`, stalling instructions first wait for the tick and then for their own condition.

## Assembler

`tools/peasm.py` needs only Python 3.8 or later. One instruction per line, `;` starts a comment,
`name:` is a label.

- `.equ NAME expr` defines a constant. `-D NAME=value` on the command line overrides it.
  `CLK` is predefined as 50000000.
- `.pin NAME uio0` and `.reg NAME r0` define aliases.
- `.if expr`, `.else`, `.endif` choose source lines; any value but 0 is true. They can be nested.
- `set`, `clr`, `drv`, `rel` take one to four pins of the same group and assemble to `pins`/`dirs`.
- `li rd, n` loads a 16-bit value in one or two instructions.
- `delay rd, n` takes exactly n cycles (n from 2) and destroys rd.

A UART bit period is `CLK / baud`: 434 cycles for 115200 baud at 50 MHz, an error of 0.006 %.

## Host port

SPI mode 0, MSB first: `ui0` SCK, `ui1` MOSI, `ui2` CS (active low), `uo0` MISO. SCK must be at most
**clk / 10**. Each frame starts with CS falling:

    {write, space[2:0], engine[3:0]}   address   data ...

The address advances by itself, except in the FIFO space where it is ignored. Engine 15 writes to
all engines at once.

| Space | Address | Contents |
|---|---|---|
| 0 registers | 0 | bit 0 run, bit 1 flush FIFOs (write only) |
| | 1 | status, read only: 0 run, 1 halted, 2 late, 3 FIFO to engine full, 4 byte available, 5 illegal, 6 overflow |
| | 2, 3 | pin mask, low and high byte |
| | 4 | program counter |
| | 5 | version in bits 7:4, number of engines in bits 3:0 |
| 1 program | 0-127 | 16-bit instructions, high byte first; only while stopped |
| 2 FIFO | - | bytes to and from the engine, 4 deep each way |

Reading the FIFO while it is empty gives 0 and removes nothing. Only the status tells such a 0 from a
real one. A byte that arrives during the read stays for the next read.

To load a program: write 2 to register 0, write the program to space 1, write the pin mask, then
write 1 to register 0. Clearing *run* stops the engine, clears its registers and releases its pins.

After `rst_n`, all engines are stopped, all pins are released and the FIFOs are empty. Program
memory is undefined, so load a program before setting *run*. `test/pe_host.py` is a working host.
