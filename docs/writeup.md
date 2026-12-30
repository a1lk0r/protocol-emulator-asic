# Design and verification write-up

This chip has no UART, SPI or I2C circuit in it. It has two small processors, called engines, that are
good at one thing: changing and reading pins at exactly the right clock cycle. A protocol is a program
of at most 128 instructions, loaded after power-up.

To test that claim we designed the hardware with UART, SPI and I2C in mind, and then wrote a host for
**SWD**, the ARM debug protocol. It has a data line that changes direction several times per
transaction, and a reply that decides what happens next. It needed one new program and **no hardware
change**.

| | |
|---|---|
| Protocols running in simulation | UART (TX, RX), SPI controller (modes 0-3), I2C controller (100 kHz to 1 MHz), SWD host |
| Size | 46.8 % of the 8x4 tile core area, two engines |
| Timing after layout | meets 50 MHz with 6.3 ns to spare in the slow corner (1.08 V, 125 °C) |
| Tests | 34 simulation tests with one and with two engines, 32 assembler tests |

Nothing here has been tried on silicon or with real devices yet.

## The main idea: programs state deadlines

Bit-banging on a normal processor means counting instructions between two pin changes. Every branch has
to be padded to the same length, and each change to the code breaks the timing.

Here, each engine has a timer that ticks once per `period`. Any instruction can carry the suffix `.s`,
which means "execute on the next tick". This is the core of the UART transmitter:

```
        clr.s  TX                 ; start bit
bits:   out.s  TX, r0             ; data bits, LSB first
        djnz   r1, bits
        set.s  TX                 ; stop bit
```

The bit width comes from the timer. The loop instruction between two bits does not affect it, and
errors do not add up over a frame. Three more rules make this dependable:

- **Every instruction takes one cycle**, including taken jumps, unless it is waiting for something.
- **Missed deadlines are visible.** If a `.s` instruction arrives after its tick, a sticky *late* flag is
  set. The program can branch on it and the host can read it, so a program that is too slow for its bit
  rate says so instead of silently sending bad bits.
- **Waits can time out on the same tick.** That is enough to follow I2C clock stretching or to give up on
  a missing edge.

The idea of a small I/O processor is not new; the PIO blocks of the RP2040 are a well-known example. The
main differences are that an engine here is a complete little processor (four 16-bit registers, an ALU
with parity, subroutine calls) with its own 128-instruction memory. It can therefore handle a whole
transaction, including checking a reply and choosing what to do next, without help from the host.

## Is it really flexible?

| Program | Instructions | What it needed from the hardware |
|---|---|---|
| UART transmit | 15 | deadlines |
| UART receive | 20 | waiting for an edge, then sampling at a chosen offset |
| SPI controller | 21 | output and input in the same bit; pausing when the host is slow |
| I2C controller | 46 | open drain, reading back a line it has released, clock stretching |
| SWD host | 96 | nothing new |

SWD was on our list of possible extensions from the start, so it was not a surprise. But no instruction was
added for it, and the chip layout with two engines was finished before the program was written.

The host sends one request byte. The engine sends the request, releases the line, reads the ACK, and
then takes one of three paths: read 32 bits and check parity, turn the line around and write 32 bits with
parity, or give up cleanly so that the host can retry.

Tests also show one chip, without a reset in between, acting as UART, I2C, SPI and I2C again, and running
two protocols at the same time on its two engines (UART next to I2C, and UART next to SWD).

## Verification

A passing test only means something if the test can fail. We used four methods, chosen so that each one
covers a weakness of the others.

**1. Independent peers.** Each protocol is tested against a model of the device at the other end. The models
work from pin levels and time only and share no code with the engine programs. They also check rules, not only
data:

- UART: the peer's baud rate is off by up to 3 %; bad parity, bad stop bits, line breaks and glitches.
- SPI: all modes, both bit orders, random clock dividers, a host that is slow to empty the FIFO.
- I2C: slowest allowed rise times, latest allowed data, random clock stretching, NACK, repeated start.
- SWD: starts in JTAG mode as a real debug port does, random WAIT replies, FAULT and recovery, wrong
  parity, and an error if both sides ever drive the data line.

**2. Constrained-random programs against a reference model.** A Python model of the engine runs in lockstep
with the RTL. Every register, flag, output and FIFO handshake is compared on every clock cycle. One run
is 300 random programs and about 115,000 cycles, and fails if any opcode was never executed.

**3. Planted bugs.** We broke the design on purpose, one change at a time, and checked that some test
failed. We did this by hand for 36 changes, in the RTL and in the programs. All were caught in the end, and
the exercise paid off: one fault, in which reading one engine's data also emptied the other engine's FIFO,
passed every older test. Only the new test that runs two protocols at once caught it.

**4. The netlist.** The pin-level and protocol tests use only the chip's pins, so the same files run on the gate-level
netlist after layout. This is a functional simulation without wire delays; timing is covered by
static timing analysis.

### Bugs found

| Bug | Found by |
|---|---|
| Clearing the *late* flag in the same cycle as a new missed deadline lost the new one (RTL) | random programs, on the second and third seed |
| The SWD program paused the clock before its 8 idle cycles while waiting for the host (two places) | the rule check in the SWD peer |
| A delay of 257 cycles came out as 256 (assembler) | assembler tests |
| A byte was lost if it arrived while the host was reading an empty FIFO (RTL) | reading the code |

The last one passed every test, because our test host always checked the status before it read. There is now
a test in which the host does not check; it fails on the old RTL.

### What is not covered

- The same AI model wrote the design and the peers. They share no code, but they could share a
  misunderstanding of a specification. Only real devices can rule that out.
- There is no formal verification.
- The planted bugs are not an automated part of the test suite.

## Physical design

The design uses the Tiny Tapeout flow for IHP CMOS5L with flip-flop instruction memory.

| After layout, 50 MHz | One engine, first version | One engine, faster fetch | Two engines |
|---|---|---|---|
| Core area used | 24.1 % | 24.0 % | 46.8 % |
| Setup slack, slow corner | 0.70 ns | 7.03 ns | 6.30 ns |
| Setup slack, typical corner | 7.91 ns | 11.84 ns | 11.35 ns |
| Hold slack, worst corner | 0.09 ns | 0.09 ns | 0.10 ns |
| Routing DRC, LVS and antenna errors | 0 | 0 | 0 |
| Slew / capacitance / fanout warnings | 0 / 17 / 29 | 4 / 5 / 7 | 39 / 21 / 23 |
| Tiny Tapeout precheck | pass | pass | pass |
| Gate-level tests | pass | pass | pass, SWD included |

The two-engine figures are from the build of commit `4ee0989`, the last change to the hardware.

The flow reports the slew, capacitance and fanout limits as warnings, and we left them in. The slew
warnings are 39 pins on two nets, at most 3 % over the limit. The worst capacitance is 34 % over. Of
the 21 nets over the capacitance limit, 16 carry write data from the host port to the instruction memory
and 5 are address lines inside it. The slack in the table already includes these loads. The counts change
with placement: the previous two-engine build, one flip-flop smaller, had no slew or capacitance warnings.

The first version barely met timing. Its slowest path decided whether the current instruction had to
stall, used that to pick the next address, and then drove that address across a 128-word memory, all in one
cycle. The fix was to stop asking: the address now assumes that the instruction completes, and a stall
simply keeps the old instruction. That gained 6.3 ns without changing the behaviour of any instruction, and
made room for the second engine.

## Limits

- 128 instructions per engine and one level of subroutine calls.
- FIFOs are 4 bytes deep, so the host has to keep up or the program has to be able to pause.
- Inputs are seen two to three cycles after they change. This limits the fastest protocols: with a 50 MHz clock,
  SPI and SWD reach 8.3 MHz and UART receive 2.5 Mbaud.
- The I2C controller does not arbitrate between several controllers. All programs except UART receive are the
  controller side; there is no SPI or I2C target program.
- One instruction can drive a pin pair with opposite levels, but there is no USB or Ethernet program.

## How AI was used

This project was built with Claude Code, an AI coding agent by Anthropic. This is what each side did:

- **The AI** proposed the architecture and instruction set, and wrote the RTL, assembler, protocol programs, tests,
  scripts and documentation, including the first draft of this text. It ran the simulations and builds,
  read the reports and tracked down the bugs above.
- **The author** set the goal and constraints, and decided on direction at each step: when to move on, to fix
  the slowest path before adding a second engine, to go to two engines, and to use SWD as the flexibility test.
- TODO(author): describe how you reviewed the design and code yourself.

We did not take the AI's word that something worked. Results count here only if a repeatable test or a tool
report shows them. It was also wrong several times: it first called the timing comfortable when only
0.7 ns were left, and while debugging SWD it first blamed the test model twice, before a measurement showed
that its own program was at fault.

## Try it

```sh
pip install -r test/requirements.txt      # also needs Icarus Verilog
cd test
pytest test_asm.py
make -B                                   # all simulation tests, two engines
make -B LOCKSTEP_SEED=7                   # other random programs
```

The [architecture document](isa.md) describes every instruction and the host port. The programs are in
[`programs/`](../programs), and [`test/pe_host.py`](../test/pe_host.py) shows how a host loads and runs them.
