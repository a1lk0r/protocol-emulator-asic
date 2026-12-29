## How it works

A small processor built to read pins, drive pins and keep time. Serial protocols are programs that a host loads over SPI, so new protocols can be added after the chip is made.

Every instruction takes one clock cycle, and any instruction can be told to execute on the next tick of a hardware timer. Programs therefore state when a pin changes instead of counting instructions.

The architecture, instruction set, assembler and host port are described in [isa.md](https://github.com/a1lk0r/protocol-emulator-asic/blob/main/docs/isa.md).

**Status:** the engine, assembler and host port work in simulation, with square wave and UART transmit programs. More protocols are to follow.

## How to test

In simulation, run `make -B` in `test/`. On the chip, with a 50 MHz clock:

1. Connect an SPI controller (mode 0, up to 5 MHz) to `ui[0]` SCK, `ui[1]` MOSI, `ui[2]` CS and `uo[0]` MISO.
2. Assemble a program: `python tools/peasm.py programs/uart_tx.pasm -o uart_tx.hex`.
3. Load it, set the pin mask to 1 and start the engine as described in isa.md.
4. Write bytes to the FIFO. They appear on `uio[0]` as 115200 baud, 8N1.

## External hardware

An SPI host, such as the RP2350 on the demo board.
