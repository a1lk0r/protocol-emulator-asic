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

## Run the tests

Needs Icarus Verilog and `pip install -r test/requirements.txt`.

```sh
cd test
pytest test_asm.py       # assembler
make -B                  # the chip
```

## License

Apache 2.0, see [LICENSE](LICENSE).
