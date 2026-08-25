# rv32i — uvmgen

**uvmgen** is a UVM testbench template generator: describe the pins of a design
in a few lines of YAML and it writes a complete, structurally sound UVM
environment around them — interfaces, sequence items, drivers, monitors,
sequencers, agents, functional coverage, a scoreboard, virtual sequences,
tests, a testbench top, a compile filelist and a Makefile.

It has no runtime dependencies beyond the Python standard library (PyYAML is
only needed if you write the config in YAML rather than JSON), and the
templates are plain text files you can copy and edit.

```
uvmgen.yaml  ──►  uvmgen gen  ──►  tb/
                                    agents/<name>/  if, seq_item, driver, monitor,
                                                    sequencer, coverage, agent,
                                                    agent_cfg, seq_lib, pkg
                                    env/            env_cfg, scoreboard,
                                                    virtual_sequencer, vseq_lib,
                                                    env, env_pkg
                                    tests/          base_test, <test>_test, test_pkg
                                    tb/             <project>_tb_top.sv
                                    filelist.f, Makefile, README.md
```

## Quick start

```sh
python -m uvmgen init -p my_ip -o my_ip.yaml   # starter description
$EDITOR my_ip.yaml                              # describe your pins
python -m uvmgen gen -c my_ip.yaml -o tb        # generate
cd tb && make TEST=sanity SIM=xrun              # run
```

Generate the worked RV32I example that ships with this repository:

```sh
python -m uvmgen gen -c examples/rv32i_core.yaml -o tb
```

Installing it as a command (`uvmgen …` instead of `python -m uvmgen …`) is
optional:

```sh
pip install -e .
```

## Describing a design

```yaml
project: rv32i            # name prefix for every generated type
clock: clk
reset: rst_n
reset_active_low: true
clock_period_ns: 10

scoreboard: true          # generate a scoreboard with one export per agent
coverage: true
virtual_sequencer: true   # generate a vseqr + one virtual sequence per test

tests: [sanity, random]   # one test class + one virtual sequence each

agents:
  - name: imem
    desc: instruction fetch port
    role: slave           # master drives "out" signals, slave drives "in" ones
    active: true          # false (or role: passive) builds a monitor-only agent
    coverage: true
    signals:
      - {name: instr_req,   width: 1,  dir: out, desc: fetch request}
      - {name: instr_addr,  width: 32, dir: out}
      - {name: instr_rdata, width: 32, dir: in}

dut:                      # optional: wire the DUT up in the testbench top
  module: rv32i_core
  instance: dut
  stub: true              # also generate a stub so the TB runs before the RTL
  parameters: {RESET_ADDR: "32'h0000_0000"}
  connections:
    clk_i: clk
    instr_req_o: imem_if.instr_req
```

### The DUT stub

`stub: true` writes `tb/<module>_stub.sv`: a module with the right name and a
port list derived from the interfaces, every output parked at `'0`. It is added
to `filelist.f`, so the testbench compiles, elaborates and runs a test to
completion before any RTL exists — useful for checking the environment itself.

Port directions are not guessed from the port names. A port is an **input**
exactly when the testbench actively drives the signal behind it, which comes
out right for all three agent kinds:

| agent | testbench drives | so the stub port is |
|-------|------------------|---------------------|
| `master` | the `out` signals | input for `out`, output for `in` |
| `slave`  | the `in` signals  | output for `out`, input for `in` |
| `passive`| nothing           | output for everything |

With no `connections:` map the stub is wired by signal name
(`addr` ⟵ `bus_if.addr`); uvmgen refuses to guess if two agents share a signal
name and asks for an explicit map. Delete the stub file and its line in
`filelist.f` once the real design is in place.

### Signal directions

`dir` is always written **from the master's point of view**, the way a
datasheet timing diagram shows it: `out` is driven by the initiator, `in` comes
back from the responder. The generator derives the rest:

| agent `role` | driver drives  | driver samples | clocking block |
|--------------|----------------|----------------|----------------|
| `master`     | `out` signals  | `in` signals   | `mst_cb`       |
| `slave`      | `in` signals   | `out` signals  | `slv_cb`       |
| `passive`    | nothing        | everything     | `mon_cb`       |

So a memory model that answers the core's fetches is described with exactly the
same signal table as the core-side agent would be — only `role` differs.

`width` may be an integer or an expression (`width: DATA_W` gives
`[DATA_W-1:0]`). `dir` accepts the usual aliases (`output`, `input`, `i`, `o`).
A bare string is shorthand for a one-bit output: `signals: [req, ack]`.

## Commands

| command | what it does |
|---------|--------------|
| `uvmgen init [-p NAME] [-o FILE]` | write a starter description |
| `uvmgen check -c FILE` | validate a description and summarise it |
| `uvmgen list -c FILE` | print the files that would be generated |
| `uvmgen gen -c FILE -o DIR` | generate the testbench |
| `uvmgen dump-templates -o DIR` | copy the built-in templates to customise |

`gen` never overwrites an existing file: re-running it after you have edited a
driver adds any new files and reports the rest as skipped. Use `--force` (with
`--backup` if you like) to overwrite, and `--dry-run` to see the plan first.

Custom templates are ordinary text files:

```sh
uvmgen dump-templates -o my_templates
$EDITOR my_templates/agent/driver.svh.tmpl
uvmgen gen -c my_ip.yaml -o tb --template-dir my_templates
```

## What is generated, and what you still have to write

The output compiles and runs as-is against a DUT stub: the sequences randomise
transactions, the driver wiggles pins, the monitor publishes items, the
scoreboard counts them and the test prints `*** TEST PASSED ***`. Four places
carry a `TODO` because only you know the protocol:

1. `tb/<project>_tb_top.sv` — instantiate the DUT (or describe it under `dut:`
   in the config and it is instantiated for you; `stub: true` even writes a
   placeholder design so the testbench runs today).
2. `<agent>_driver.svh` — `drive_item()` presents the request for one clock;
   replace it with the real handshake.
3. `<agent>_monitor.svh` — `transaction_seen()` guesses at a request/valid
   signal; refine it so it is true exactly once per transaction.
4. `<project>_scoreboard.svh` — the `check_*()` hooks only count transactions;
   add the reference model.

Everything else — factory registration, config objects, the config_db plumbing,
`uvm_analysis_imp` declarations, virtual sequencer wiring, objections, the
reset-aware driver loop, coverage groups, the filelist ordering — is written
for you.

## The generated Makefile

```sh
make                                  # default test, xrun
make TEST=random SIM=vcs SEED=7
make TEST=sanity WAVES=1 VERBOSITY=UVM_HIGH
make clean
```

`SIM` accepts `xrun`, `vcs` and `questa`.

## Repository layout

```
uvmgen/
  minitemplate.py   dependency-free mustache-style template engine
  config.py         the YAML/JSON schema, validation and derived values
  generator.py      the manifest: which template writes which file
  cli.py            command line front end
  templates/        the SystemVerilog templates
examples/
  rv32i_core.yaml   an RV32I core: imem, dmem, irq and a passive retire agent,
                    plus a generated DUT stub (there is no RTL here yet)
  simple_bus.json   the same thing in JSON, single agent, no virtual sequencer
tests/              unit tests, including structural checks on generated code
```

## Tests

```sh
python3 -m unittest discover -s tests -t .
```

The suite covers the template engine, config validation, the generated file
set, and a structural check of every generated SystemVerilog file (balanced
`class`/`endclass`, `begin`/`end`, `fork`/`join`, parentheses and braces, no
unrendered template markers, every class registered with the factory).
