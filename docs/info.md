## How it works

Two small processors built to read pins, drive pins and keep time. Serial protocols are programs that a host loads over SPI, so new protocols can be added after the chip is made. Each engine runs its own program, so two protocols can run at once.

Every instruction takes one clock cycle, and any instruction can be told to execute on the next tick of a hardware timer. Programs therefore state when a pin changes instead of counting instructions.

The architecture, instruction set, assembler and host port are described in [isa.md](https://github.com/a1lk0r/protocol-emulator-asic/blob/main/docs/isa.md).

**Status:** UART transmit and receive, an SPI controller (modes 0-3), an I2C controller (100 kHz to 1 MHz) and an SWD host work in simulation. The SWD program was added after the hardware was finished, without changing it.

## How to test

In simulation, run `make -B` in `test/`. On the chip, with a 50 MHz clock:

1. Connect an SPI controller (mode 0, up to 5 MHz) to `ui[0]` SCK, `ui[1]` MOSI, `ui[2]` CS and `uo[0]` MISO.
2. Assemble a program: `python tools/peasm.py programs/uart_tx.pasm -o uart_tx.hex`.
3. Load it, set the pin mask to 1 and start the engine as described in isa.md.
4. Write bytes to the FIFO. They appear on `uio[0]` as 115200 baud, 8N1.

The README lists the other programs and their pins.

## External hardware

An SPI host, such as the RP2350 on the demo board. I2C needs pull-up resistors to 3.3 V on `uio[2]` and `uio[3]`, and SWD needs one on `uio[5]`.
