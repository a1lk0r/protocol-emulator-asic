![](../../workflows/gds/badge.svg) ![](../../workflows/docs/badge.svg) ![](../../workflows/test/badge.svg)

# Programmable protocol emulator

An open-source chip that speaks serial protocols in software. It has no UART, SPI or I2C circuit; it has two small processors whose instructions read pins, drive pins and keep time. A protocol is a program that you load after power-up, so the chip can learn new protocols after it is made.

Built for IHP 130 nm CMOS5L through Tiny Tapeout (8x4 tiles), for the Jane Street protocol emulator ASIC competition.

- **Exact timing without counting instructions.** Add `.s` to any instruction and it runs on the next timer tick.
- **Two protocols at once**, one per engine.
- **Tested on a protocol the hardware has no support for:** the SWD debug host needed a new program and no hardware change.

It works in simulation, including on the gate-level netlist. It has not been made yet.

## Where to look

| | |
|---|---|
| [Design and verification write-up](docs/writeup.md) | Start here: the idea, how it was tested, results, limits, and how AI was used |
| [Architecture and instruction set](docs/isa.md) | Every instruction, the assembler and the host port |
| [`programs/`](programs) | Example programs |
| [`tools/peasm.py`](tools/peasm.py) | Assembler, needs only Python |
| [`src/`](src) | Verilog |
| [`test/`](test) | Tests, described in [test/README.md](test/README.md) |

## Programs

Options are constants, set with `-D NAME=value` when assembling. Limits are for any clock frequency.

| Program | Pins | Options | Limit |
|---|---|---|---|
| `uart_tx.pasm` | TX `uio0` | `BAUD`, `PARITY` (0 none, 1 odd, 2 even) | 3 clocks per bit |
| `uart_rx.pasm` | RX `ui3` | `BAUD`, `PARITY`, `STATUS` (1 reports errors with every byte) | 20 clocks per bit |
| `spi_controller.pasm` | CS `uio0`, MOSI `uio1`, MISO `uio2`, SCK `uio3` | `MODE` (0-3), `LSB`, `HALF` (clocks per half SCK period) | `HALF` 3, so SCK = clk / 6 |
| `i2c_controller.pasm` | SCL `uio2`, SDA `uio3`, both with pull-ups | `RATE` | tested at 100 kHz, 400 kHz and 1 MHz with a 50 MHz clock |
| `swd_host.pasm` | SWCLK `uio4`, SWDIO `uio5` with a pull-up | `HALF` (clocks per half SWCLK period) | `HALF` 3, so SWCLK = clk / 6 |
| `square.pasm` | `uio0` | `HALF` | 3 clocks per half period |

For example, SPI mode 3 at 1 MHz from a 50 MHz clock:

```sh
python tools/peasm.py programs/spi_controller.pasm -D MODE=3 -D HALF=25 -o spi.hex
```

Each source file starts with the bytes the host sends and receives. The I2C controller takes small commands (START, STOP, transfer a byte), so a host can build any transaction, and it waits for targets that stretch the clock. The SWD host runs a whole transaction per request byte. The I2C controller does not arbitrate between controllers, and the SWD host does not support overrun detection.

## Add your own protocol

No Verilog is involved: write a program, simulate it, load it. As an example, here is a one-wire format like that of WS2812 LEDs. A bit is a high pulse, 0.4 µs long for a 0 and 0.8 µs for a 1. Save this as `programs/led.pasm`:

```
.pin LED uio0
        drv    LED
        li     r2, CLK / 2500000  ; a tick every 0.4 us
        period r2
next:   pull   r0, hi             ; wait for a byte from the host
        ldi    r1, 8
        start
bits:   set.s  LED                ; first third: always high
        out.s  LED, r0, msb       ; second third: the data bit
        clr.s  LED                ; last third: always low
        djnz   r1, bits
        jmp    next
```

**Simulate it.** Save this as `test/test_led.py`, then run `make -B COCOTB_TEST_MODULES=test_led` in `test/`:

```python
import cocotb
from pe_host import program
from test import pin_edges, setup

@cocotb.test()
async def test_led(dut):
    host = await setup(dut)
    await host.load(program("led.pasm"), mask=1)    # the engine may drive uio0 only
    await host.start()
    edges = cocotb.start_soon(pin_edges(dut, 0, 16))
    await host.send([0xA5])
    e = await edges
    assert [b - a for a, b in zip(e[::2], e[1::2])] == [40, 20, 40, 20, 20, 40, 20, 40]  # clocks at 50 MHz
```

**Load it on the chip.** Run `python tools/peasm.py programs/led.pasm -o led.hex`, then send these SPI frames (hex, one CS pulse each):

| Frame | Meaning |
|---|---|
| `80 00 02` | stop engine 0 and empty its FIFOs |
| `90 00` and the words of `led.hex`, high byte first | load the program |
| `80 02 01 00` | allow the engine to drive `uio0` only |
| `80 00 01` | run |
| `A0 00 A5` | send the byte A5 to the program |

[docs/isa.md](docs/isa.md) describes every instruction and the host port, and [`test/pe_host.py`](test/pe_host.py) is a complete host.

## Run the tests

Needs Icarus Verilog and `pip install -r test/requirements.txt`.

```sh
cd test
pytest test_asm.py       # assembler
make -B                  # the chip
```

## License

Everything in this repository, including the hardware design, programs, tools, tests and documentation, is licensed under Apache 2.0. See [LICENSE](LICENSE).
