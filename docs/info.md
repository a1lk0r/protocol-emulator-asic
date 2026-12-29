## How it works

A small programmable pin engine intended to implement serial protocols (UART, SPI, I2C) in firmware rather than fixed logic.

**Current status: toolchain bring-up.** The RTL is still the Tiny Tapeout template example: `uo_out = ui_in + uio_in`. It is hardened at 8x4 tiles to prove the RTL-to-GDS and precheck flow before the engine is added.

## How to test

Run `make -B` in `test/`. The cocotb test drives `ui_in` and `uio_in` and checks their sum on `uo_out`.

## External hardware

None at this stage.
