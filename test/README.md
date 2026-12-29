# Tests

Simulation uses [cocotb](https://docs.cocotb.org/) and Icarus Verilog. Install the Python packages with
`pip install -r requirements.txt`.

```sh
pytest test_asm.py                          # assembler
make -B                                     # everything, two engines
make -B ENGINES=1                           # one engine
make -B COCOTB_TEST_MODULES=test_swd        # one file
make -B LOCKSTEP_SEED=2                     # other random programs
```

| File | Contents |
|---|---|
| `test.py` | Engine and host port, through the pins only |
| `test_uart.py`, `test_spi.py`, `test_i2c.py`, `test_swd.py` | Each program against an independent model of the other device |
| `test_lockstep.py`, `model.py` | Random programs, compared with a reference model on every cycle |
| `test_asm.py` | Assembler |
| `pe_host.py` | What a host does: load a program, start it, move bytes |

All files except the lockstep test also run on the gate-level netlist. The `gds` workflow does this after layout. To
do it locally, set `PDK_ROOT`, copy the netlist to `gate_level_netlist.v` and run `make -B GATES=yes`.

`make` writes the waveform to `tb.fst`. Open it with `gtkwave tb.fst tb.gtkw` or `surfer tb.fst`.
