![](../../workflows/gds/badge.svg) ![](../../workflows/docs/badge.svg) ![](../../workflows/test/badge.svg) ![](../../workflows/fpga/badge.svg)

# Programmable protocol emulator

An open-source ASIC that implements serial protocols in firmware, for IHP 130 nm CMOS5L through Tiny Tapeout.

- [Architecture and instruction set](docs/isa.md)
- [Datasheet page](docs/info.md)
- `tools/peasm.py`: assembler. `programs/`: example programs.
- `src/`: RTL. `test/`: tests.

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

The I2C controller takes small commands (START, STOP, transfer a byte), so a host can build any transaction, including repeated start. It waits for targets that stretch the clock. It does not arbitrate between several controllers. The commands are listed at the top of the source file, and `test/test_i2c.py` shows a host using them.

The SWD host (debug probe side for ARM chips) was written after the hardware, without changing it. The host sends one request byte per transaction; the engine handles the turnarounds, checks the ACK, computes parity and adds the idle clocks. Overrun detection is not supported. The commands are listed at the top of the source file, and `test/test_swd.py` shows a host connecting and accessing memory.

## Run the tests

Needs Icarus Verilog and `pip install -r test/requirements.txt`.

```sh
pytest test/test_asm.py          # assembler
cd test && make -B               # chip as built, two engines
make -B ENGINES=1                # chip with one engine
make -B LOCKSTEP_SEED=2          # other random programs for the reference model comparison
```

## What is Tiny Tapeout?

Tiny Tapeout is an educational project that aims to make it easier and cheaper than ever to get your digital and analog designs manufactured on a real chip.

To learn more and get started, visit https://tinytapeout.com.

## Resources

- [FAQ](https://tinytapeout.com/faq/)
- [Digital design lessons](https://tinytapeout.com/digital_design/)
- [Learn how semiconductors work](https://tinytapeout.com/siliwiz/)
- [Join the community](https://tinytapeout.com/discord)
- [Build your design locally](https://www.tinytapeout.com/guides/local-hardening/)

## What next?

- [Submit your design to the next shuttle](https://app.tinytapeout.com/).
- Edit [this README](README.md) and explain your design, how it works, and how to test it.
- Share your project on your social network of choice:
  - LinkedIn [#tinytapeout](https://www.linkedin.com/search/results/content/?keywords=%23tinytapeout) [@TinyTapeout](https://www.linkedin.com/company/100708654/)
  - Mastodon [#tinytapeout](https://chaos.social/tags/tinytapeout) [@matthewvenn](https://chaos.social/@matthewvenn)
  - X (formerly Twitter) [#tinytapeout](https://twitter.com/hashtag/tinytapeout) [@tinytapeout](https://twitter.com/tinytapeout)
  - Bluesky [@tinytapeout.com](https://bsky.app/profile/tinytapeout.com)
