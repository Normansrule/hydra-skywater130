# HYDRA-130

HYDRA-130 is a hardware scheduler for chips that carry more than one kind of compute engine. You hand it a job
(say, an 8×8×8 matrix multiply), it predicts how long every engine would take, sends the job to the cheapest
engine that is allowed to run it, then measures what really happened and corrects its own model, with no
firmware in the loop. This repository holds the register-transfer level (RTL) design, the engines it schedules,
the testbenches and proofs, the field-programmable gate array (FPGA) images and the tools that build the project
page. It's for people who design or study heterogeneous hardware: anyone curious how a scheduler can decide
between a central processing unit (CPU), a graphics processing unit (GPU) and a tensor processing unit (TPU) in
hardware, and how far each claim here has actually been checked.

<p align="center">
  <a href="https://normansrule.github.io/hydra-skywater130/"><picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/img/site_button.dark.svg">
    <img src="docs/img/site_button.svg" width="460" alt="View the full site: the Silicon Atlas">
  </picture></a>
</p>

[Zoom into the tile](https://normansrule.github.io/hydra-skywater130/) ·
[Explore the layout](https://normansrule.github.io/hydra-skywater130/#layout) ·
[Replay a decision](https://normansrule.github.io/hydra-skywater130/#demos/crossover/4391) ·
[Set it up](#setup-and-usage) ·
[Evidence](#verification-and-evidence) ·
[The Tiny Tapeout tile](https://github.com/Normansrule/tinytapeout-hydra) ·
Maintained by [@Normansrule](https://github.com/Normansrule)

> **Where things stand, by revision.** The **Tiny Tapeout tile** is the scheduler alone; its v3.17 harden has a
> clean sign-off record from one LibreLane run, which is not fabricated or tested silicon. Tiny Tapeout's own
> GitHub GDS flow, which builds the submission, does not yet finish: its Verilator 5.018 lint stops on one reset
> loop in `src/project.v` that the local Verilator 5.032 accepts. The **SkyWater 130
> OpenFrame chip** top holds the scheduler, a pad multiplexer and the serial peripheral interface (SPI); it is
> simulated through its pads and has never been hardened. The CPU, GPU and TPU slots run in **system-tile
> simulations**, not in that top. **No FPGA image has run on a board yet.** The security blocks are checked IP
> that no build instantiates. Fully homomorphic encryption (FHE) and sequestered execution (SE) are
> specifications, and the host driver refuses jobs that ask for them.

<p align="center">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/hero.dark.svg">
  <img src="docs/img/hero.svg" width="100%" alt="HYDRA-130 lead figure. Left: the Tiny Tapeout tile's sign-off facts from its v3.17 harden (timing met at all nine corners, design rules, LVS and antenna clean, 12 slew warnings at the slowest corner), the gate-level result, the proof tasks, the GPU engine's kernel count and a note that the security blocks are checked IP in no build. Right: an area chart, not a floorplan, with each separately synthesized block drawn to its standard-cell area and an illustrative dispatch to the systolic array.">
</picture>
</p>

## Key features

- **A scheduler that checks its own guesses.** A roofline cost model (compute time against operand traffic, plus
  queue depth and an energy term) prices every engine; one shared cost engine walks the engine rows two cycles
  each; the scoreboard hands out tags; each completion moves that engine's calibration factor toward the
  measured time.
- **Eligibility before cost.** An engine that can't perform the operation or represent the data type is
  refused before any cost is compared, and ABI version 2 (the job header's application binary interface) can
  force an engine or refuse a mode, with no silent fallback.
- **Real engines behind it.** A 4×4 INT8 systolic array (the TPU), a 4-lane vector unit, number-theoretic
  transform (NTT) butterflies at three moduli, the Pixelstorm GPU and the Sixfold 64-bit RISC-V CPU, each checked
  in simulation against an independent model.
- **Three targets, kept apart.** The scheduler-only Tiny Tapeout tile, the SkyWater 130 OpenFrame chip, and ten
  FPGA build plans. Nothing proved for one is claimed for another.
- **The Silicon Atlas.** A self-contained project page built from the repository itself. It opens on the tile's
  real routed layout (64,429 cells and 19,383 nets from the v3.17 harden, each cell drawn from the process design
  kit's own layout of its type) and zooms in as you scroll while one dispatch decision plays on it: every wire
  glows while its net is high in a gate-level simulation of the hardened netlist, in the manner of
  [Visual 6502](http://www.visual6502.org/). Behind that: what each of 18 builds actually instantiates (read from
  the compiler), 34 block cards written from the RTL with file and line citations, and 14 replays of passing
  tests you can step through cycle by cycle.
- **Honest evidence.** Every simulation runs through `scripts/runsim.sh`, deliberate breaks must be caught,
  every number on the page comes from tool output, and `make site-check` fails the moment the page is older than
  the sources it describes.

## Screenshots

The atlas in motion, filmed from the page itself in a headless browser (every frame draws the tile's own layout
and the gate-level recording):

<p align="center">
  <img src="docs/img/story.webp" width="100%" alt="The atlas's opening story filmed from the page: the hardened tile's whole routed layout, the dispatch unit's cells coloured by block, one decision lighting the wires cycle by cycle, single standard cells, the cells and four metal layers pulled apart into a turning 3D stack, and the whole tile again with the 2,850 nets that switched.">
</p>

The atlas opens on the hardened tile and zooms in as you scroll. These are its six steps, shot from the page
itself (the die is always drawn dark, like a mask; the rest of the page follows your light or dark setting):

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/atlas-story.dark.png">
  <img src="docs/img/atlas-story.png" width="100%" alt="The atlas opening: the title HYDRA-130 and one sentence on what it does, beside the whole routed layout of the Tiny Tapeout tile drawn from its v3.17 harden, with a scale bar and the gate-level cycle counter.">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/atlas-dispatch.dark.png">
  <img src="docs/img/atlas-dispatch.png" width="100%" alt="Step 2: the dispatch unit's cells coloured by RTL block (cost engine amber, select and dispatch blue, calibration violet, scoreboard green), spread across the die among the register map and SPI cells, with labels at each block's median position.">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/atlas-decision.dark.png">
  <img src="docs/img/atlas-decision.png" width="100%" alt="Step 3: closer in, the cost engine's cells with the wires that are high in cycle 4,385 of the gate-level recording glowing, and a card listing each engine's cost as the sweep writes it.">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/atlas-cells.dark.png">
  <img src="docs/img/atlas-cells.png" width="100%" alt="Step 4: individual standard cells drawn from the process design kit's own layout, green diffusion, red polysilicon gates, violet local interconnect and blue metal 1, with one of the cost engine's flip-flops, a dfrtp_2, marked by alignment brackets.">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/atlas-exploded.dark.png">
  <img src="docs/img/atlas-exploded.png" width="100%" alt="Step 5: the mask pulled apart. The tile's cells and its four metal layers drawn as a turning 3D stack, each layer labelled with its count: 64,429 cells, 78,354 metal-1, 49,050 metal-2, 5,123 metal-3 and 724 metal-4 rectangles, with the nets high at the select glowing on every layer.">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/atlas-switched.dark.png">
  <img src="docs/img/atlas-switched.png" width="100%" alt="Step 6: the whole tile again with every net that is high at the select glowing amber, and the card: 2,850 nets switched to make one decision, 15% of the tile's nets, changing value 6,277 times in 28 cycles.">
</picture>

After the story, one number per screen, each on a block of colour, its fill exposed as you scroll to it; every
number is read from the layout, the gate-level recording or the FPGA simulation:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/atlas-numbers.dark.png">
  <img src="docs/img/atlas-numbers.png" width="100%" alt="By the numbers: four tiles on the dark page giving the tile\'s placed cells, its nets, the nets that switched to make one decision, and the systolic array\'s cycles for one job in the FPGA simulation, each figure over a coloured rule.">
</picture>

The same layout is a free explorer on the [Physical layout](https://normansrule.github.io/hydra-skywater130/#layout)
tab: zoom from the whole tile to single transistors, pull the layers apart in 3D and turn them, step through the recorded cycles, switch layers on and off,
select a wire to name its net and the RTL block that drives it, or find a net by name.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/atlas-layout.dark.png">
  <img src="docs/img/atlas-layout.png" width="100%" alt="The layout explorer: the tile's routed layout on the left with zoom buttons and a scale bar; on the right, playback of the gate-level recording at cycle 4,391, a find-a-net box, the selected net's details, layer switches and the cell count of each RTL block.">
</picture>

Replaying one recorded decision, with the costs, the refused engines, the tags and the SPI bytes in step:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/atlas-demo.dark.png">
  <img src="docs/img/atlas-demo.png" width="100%" alt="The atlas player at cycle 4392 of test_roofline_crossover: transport controls, a caption, the pipeline stages with the scoreboard lit, the cost table with the systolic array chosen and two engines refused, the last SPI frame and the calibration step.">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/demo_dispatch.dark.gif">
  <img src="docs/img/demo_dispatch.gif" width="100%" alt="One decision replayed from a recorded run of the tile's test test_roofline_crossover: an 8 by 8 by 8 INT8 matrix multiply is costed on every engine row. The CPU costs 1365, the vector unit 246, the systolic array 101; the butterflies and the crypto slot cannot run a matrix multiply and are refused before any cost is compared. The array wins with tag 0 and a margin of 145. On completion, 1033 measured cycles against 84 predicted move the array's calibration factor from 64 to 68.">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/demo_array.dark.gif">
  <img src="docs/img/demo_array.gif" width="100%" alt="The 4 by 4 INT8 systolic array on a 4 by 4 by 64 job, replayed from a recorded run of make tpu: operands enter from the west and north edges, skewed by one cycle per row and column, and each processing element's accumulator grows until the drain.">
</picture>

The FPGA memory image in action. No HYDRA image has run on a board yet, so this is its RTL driven through the
serial port by its own testbench (`make memboard`) and replayed byte for byte: the host reads the ID ("HYM2"),
writes both operand banks, stages a descriptor and presses GO; the scheduler sends the job to the systolic array,
which streams both banks and writes bank C; then every result is read back. The board is a drawing, and the
place-and-route numbers beside it on the page come from `docs/metrics.json`.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/demo_fpga.dark.gif">
  <img src="docs/img/demo_fpga.gif" width="100%" alt="A drawing of the ECP5 evaluation board with the ecp5-evn-mem image: host PC, USB serial, UART, serial bridge, register map, scheduler, crossbar, five engine slots (only the systolic array real) and scratchpad banks A, B and C. Each frame lights the blocks and wires one step of the recorded simulation uses: reading the ID, writing bank A, writing bank B, writing the descriptor, GO, the dispatch to the array with tag 0, its completion 33 cycles later, and the results read back from bank C.">
</picture>

The frames are drawn from recorded runs of passing tests, not typed in. One more view: the
[logical architecture](docs/img/atlas-architecture.png) of any build.

Ask the scheduler yourself on the [Scheduler](https://normansrule.github.io/hydra-skywater130/#ask) tab: describe a
job and the page costs it on every engine with the scheduler's own arithmetic, a port that
`python3 tools/ask_vectors.py --check` holds equal to the RTL on 1,000 random jobs and 38 recorded tile decisions.
The engine speeds it starts from are nominal figures, not measurements.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/atlas-scheduler.dark.png">
  <img src="docs/img/atlas-scheduler.png" width="100%" alt="The Scheduler tab: six example jobs, a form for target, operation, data type, sizes, bytes moved, hints and engine policy, and the verdict for a 4 by 4 by 4 INT8 matrix multiply on the OpenFrame chip: the vector unit gets it at cost 39 against 71 for the TPU and 173 for the CPU; the NTT and crypto slots, latency models on the chip, cannot run the operation.">
</picture>

The same job at every size shows where each engine takes over; for an INT8 matrix multiply the vector unit wins up
to n = 7 and the TPU from n = 8. The costs rise in steps because the scheduler rounds sizes to powers of two:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/atlas-sweep.dark.png">
  <img src="docs/img/atlas-sweep.png" width="100%" alt="Where each engine wins: the cost of an n by n by n INT8 matrix multiply on the CPU, vector unit and TPU for n from 1 to 256 on a log scale, with a strip below naming the engine picked: CPU at 1, vector unit from 2 to 7, TPU from 8 to 256. A dashed line marks the current size, 4.">
</picture>

The [Design review](https://normansrule.github.io/hydra-skywater130/#review) tab presents tapeout, bring-up and
FPGA slide by slide, each slide naming its evidence; the [Evidence](https://normansrule.github.io/hydra-skywater130/#evidence)
tab groups every check by kind and filters the table:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/atlas-review.dark.png">
  <img src="docs/img/atlas-review.png" width="100%" alt="The design review's first slide: HYDRA-130, a hardware scheduler that costs every engine allowed to run a job, dispatches to the cheapest and recalibrates from the measured time; three cards give each target's status: Tiny Tapeout tile hardened with sign-off clean, OpenFrame chip RTL simulated and never hardened, FPGA synthesized and simulated with no board run yet.">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/atlas-evidence.dark.png">
  <img src="docs/img/atlas-evidence.png" width="100%" alt="The Evidence tab: five buttons counting the checks by kind, 19 simulation, 7 against another model, 10 formal proof, 2 fault injection, and 11 items not done, above the table of checks with each one's scale, kind and the make command that runs it.">
</picture>

## As built: one named build

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/architecture.dark.svg">
  <img src="docs/img/architecture.svg" width="100%" alt="As built: FPGA image ecp5-evn-mem. Host program, serial port, serial bridge, SPI slave, register map, features, engine table, cost engine, select, scoreboard, calibration, crossbar, latency models, the systolic array, the streamer and the scratchpad. Logical view, not die positions.">
</picture>

This figure is generated for one build, `plans/ecp5-evn-mem.yaml`. Each box is a module the compiler elaborated
when that plan's sources were compiled (`tools/atlas_derive.py`), so a block that isn't instantiated can't be
drawn. In words: a host program talks over a serial port to a bridge, which drives the SPI register map and
loads the scratchpad; the register map feeds the scheduler; the decision goes through the crossbar either to the
systolic array, fed from scratchpad banks by a streamer, or to latency models standing in for the CPU, vector,
NTT and crypto slots.

### On the board

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/boards.dark.svg">
  <img src="docs/img/boards.svg" width="100%" alt="ULX3S wiring for the image ulx3s-85f: a PC and the board's USB serial chip on receive ball M1 and transmit ball L4; a 25 MHz oscillator on ball G2 and the reset button on D6; inside the LFE5U-85F, the UART, serial bridge, SPI slave, register map and scheduler in a row; out to the eight LEDs, header pins gp[7:0] and gp[8]. A moving light, labelled an illustration, follows one command to the LEDs. Not yet run on a board.">
</picture>

The ULX3S image, the next one to bring up, drawn from its plan and from the board file that
`tools/import_boards.py` builds from the vendor's own pin file: every block it compiles in and every ball it
uses. The site's [Boards tab](https://normansrule.github.io/hydra-skywater130/#boards) draws all ten images the
same way.

## The whole chip, as a blueprint

<img src="docs/img/blueprint.svg" width="100%" alt="Blueprint of the HYDRA-130 OpenFrame chip in its microcontroller build, from a Yosys elaboration: the OpenFrame user area, 3.167 by 4.767 mm, with 44 GPIO pads; reset, pad mux and I2C blocks on the left; the system tile with the SPI port, register map, scheduler (mom_top), cross-bar, ABI v2 front end, secure boot, and the CPU, SIMD and TPU engines; the NTT and crypto slots dashed, with no engine in this build; every bus labelled with its width in bits; the 3.2 mm hardened core block beside it; a title block.">

Drawn by `tools/atlas_blueprint.py` from a Yosys elaboration of `sky130/rtl/hydra_openframe_top.sv` (MCU=1); blocks are not to scale, the frame and core are dimensioned from their layout files. `make readme-check` fails if it no longer matches the elaboration.

## Manufacturing

What each target needs to be made, read from its hardened run and the process design kit.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/ttfit.dark.svg">
  <img src="docs/img/ttfit.svg" width="100%" alt="To scale: Caravel's chip, 3.588 by 5.188 mm, with its 66 pads (44 GPIO, 18 power, 4 corners); HYDRA's Tiny Tapeout 4x4 slot, 0.683 by 0.511 mm, drawn on it at an illustrative place; the slot enlarged with one 1x1 tile of 161.00 by 111.52 micrometres; and three GPIO pads, 80 micrometres wide, at a 216 micrometre pitch. Read from Caravel's chip_io.def, the PDK's pad sizes and Tiny Tapeout's tile_sizes.yaml.">
</picture>

<!-- manufacturing:start -->

| | Tiny Tapeout tile | OpenFrame core (hardened block) |
|---|---|---|
| die width x height | 682.64 × 511.36 µm | 3200.00 × 3200.00 µm |
| die area | 0.3491 mm² | 10.24 mm² |
| process / PDK | SkyWater SKY130 (sky130A), 130 nm | SkyWater SKY130 (sky130A), 130 nm |
| tile pins | 45 pins | — |
| chip I/O (OpenFrame) | — | 44 GPIO pads |
| package | 64-pin QFN | — |
| signal routing layers used | met1, met2, met3, met4 | met1, met2, met3, met4, met5 |
| I/O pad pitch | 216 µm | 216 µm |
| core supply (standard cells VPWR) | 1.8 V | 1.8 V |
| I/O pad supply (VDDIO) | 3.3 V | 3.3 V |
| ground (VGND) | 0 V | 0 V |
| Magic DRC | 0 | 0 |
| LVS errors | 0 | 0 |
| antenna violating nets | 0 | 0 |
| max slew violations, all corners | 12 | 4,063 |
| max fanout violations, all corners | 221 | 4,307 |

Where the I/O pad pitch comes from:

- Tiny Tapeout tile: 216 µm from `build/ext/caravel/def/chip_io.def` (Caravel's padframe (chip_io), which Tiny Tapeout chips use; 44 pad cells; spacings seen: min 216.0, max 886.0; sha256 4edf71245b532ead); command: `python3 tools/tapeout_facts.py`
- OpenFrame core (hardened block): 216 µm from `build/ext/caravel/mag/chip_io_openframe.mag` (the OpenFrame padframe layout (chip_io_openframe), GPIO pads only; the wrapper DEF holds no pad cells; 43 pad cells; spacings seen: min 216.0, max 886.0; sha256 a34d8a768e3d6917); command: `python3 tools/tapeout_facts.py`

The padframe files are fetched with:

```bash
cd ~/src/hydra-skywater130 && mkdir -p build/ext/caravel/def build/ext/caravel/mag && for f in def/chip_io.def def/openframe_project_wrapper.def mag/chip_io_openframe.mag; do curl -sSfL -o build/ext/caravel/$f https://raw.githubusercontent.com/efabless/caravel/27cbe49/$f; done && python3 tools/tapeout_facts.py
```

Every value is generated by `tools/tapeout_facts.py` into `docs/tapeout/facts.json`, with the command and source file that reproduce it; the site's [Manufacturing tab](https://normansrule.github.io/hydra-skywater130/#manufacturing) shows each one.

<!-- manufacturing:end -->

### The five-slot core block, as laid out (run fs7f)

A later layout run of the core block alone, `hydra_mcu_core`: 3 × 4.6 mm with
17 SRAM macros. The table above still describes the earlier core run. This picture is **not** the full OpenFrame
chip (its padframe and pad multiplexer have not been laid out) and **not** a tapeout sign-off. The run's sources are in
a working copy, not yet committed.

**No TPU or vector arithmetic in this core.** Of the TPU (slot 2) and the vector unit (slot 1) only control, drain
and serial logic is in this layout (394 logic cells: `u_tpu.u_ctrl`, `u_tpu.u_drain`, `u_simd.u_ctrl`, `u_simd.u_ser`, and one cell left under `u_simd.u_lanes`).
Synthesis removed the TPU's array and feeders and the vector unit's lanes, so this core cannot run their jobs as built.
Their arithmetic is in the FPGA images `ecp5-evn-tpu`, `ecp5-evn-mem` and `ecp5-evn-two` (built, never run on a board)
and is tested in simulation (`make tpu`, `make simd`).

| Check, from the run's `metrics.json` | Result |
|---|---|
| Magic DRC / route DRC / LVS / XOR / antenna nets | 0 / 0 / 0 / 0 / 0 |
| worst setup slack, 9 corners | +13.03 ns (max_ss_100C_1v60) |
| worst hold slack, 9 corners | +0.0996 ns (max_ff_n40C_1v95) |
| slew / capacitance / fanout warnings (still open) | 8,545 / 379 / 4,608 |

<img src="docs/img/core-layout.png" width="100%" alt="The 3 by 4.6 mm core block from run fs7f, drawn from its DEF. Left: 343,244 logic cells coloured by RTL block: the CPU and its caches (131,265 cells) fill the lower two thirds around eight SRAM macros; the NTT (52,620) and crypto (13,894) blocks sit at the top among the other nine macros; the scheduler and its registers (14,827) are in the middle on the left. Right: 19.9 metres of signal wire coloured by metal layer, densest in the central channel between the macro columns.">

Drawn by `tools/render_core.py` from the run's DEF in one streaming pass. The wire length it sums,
19,913,096 µm, agrees with the router's own 19,912,041 µm. Its numbers are in
[`docs/tapeout/core_layout.json`](docs/tapeout/core_layout.json), and the site's Manufacturing tab adds the slack at every corner.

## Setup and usage

You'll want WSL2 Ubuntu or a Linux machine. Read `scripts/bootstrap-ubuntu.sh` first: it installs packages with
`sudo`. Then clone, bootstrap and run a first handful of checks:

```bash
cd ~/src && git clone --recurse-submodules https://github.com/Normansrule/hydra-skywater130.git && cd hydra-skywater130 && ./scripts/bootstrap-ubuntu.sh && make bootstrap && make cost-cal tpu systile harness
```

The whole suite (simulations against independent models, formal proofs, lint, the tile's tests, the generated
figures and page). It doesn't program a board or sign off a chip:

```bash
cd ~/src/hydra-skywater130 && make verify
```

Open the atlas straight from disk (no server, no network):

```bash
cd ~/src/hydra-skywater130 && xdg-open docs/site/index.html
```

After you change RTL, re-derive the builds, re-record every trace from passing tests, and rebuild the page and
figures:

```bash
cd ~/src/hydra-skywater130 && make atlas && make readme-art && make site-check readme-check
```

After a new harden, extract its routed layout and record the gate-level decision that lights it (the run must be
built from the current `project.v`, and the recording's pins must equal the RTL trace in every cycle, or nothing
is written):

```bash
cd ~/src/hydra-skywater130 && make atlas-die RUN=$HOME/src/tinytapeout-hydra/runs/wokwi && make readme-shots
```

More: [Getting started](docs/GETTING_STARTED.md) explains each step and the line each check must print;
[Publish and test](docs/PUBLISH_AND_TEST.md) has every copy-paste command, the harden and the FPGA builds
included. An image built for one board is not safe to program onto another: check the device, package, board
revision, clock, constraints and jumpers first.

| target | what it's for | start with |
|---|---|---|
| Simulation | scheduling, arithmetic and interface behaviour | [Getting started](docs/GETTING_STARTED.md) |
| ULX3S-85F scheduler image | the host link and the scheduler in FPGA logic | [bring-up procedure](docs/bringup/ulx3s-85f.md) (not yet run on a board) |
| ECP5 engine images | real arithmetic and memory integration | [FPGA bring-up](docs/FPGA_BRINGUP.md); pick the exact board and image |
| Basys 3 | board self-test; a HYDRA image with serial and JTAG host paths (simulated, not yet built with Vivado) | [Basys 3 guide](docs/FPGA_BASYS3.md) |
| SkyWater OpenFrame RTL | pad-level integration around the scheduler | `sky130/rtl/hydra_openframe_top.sv` (never hardened) |
| Tiny Tapeout | the scheduler-only research chip | [its repository](https://github.com/Normansrule/tinytapeout-hydra) |

## What works now

| part | what it is | evidence reached | how to check |
|---|---|---|---|
| Scheduler (Mathematical Operation MUX, MOM) | cost model over five engine slots, tags, self-calibration | simulated against models; proofs on its interfaces; the tile version has been hardened (v3.17, 2026-11-18) | `make systile`, `make cost-cal`, `make tile` |
| TPU | 4×4 INT8 systolic array, also fed from scratchpad memory | simulated against an independent model; mutation-tested | `make tpu`, `make dma` |
| Vector unit | 4 lanes × 32-bit integer. **Not a GPU** | simulated; mutation-tested | `make simd`, `make dma-simd` |
| NTT butterflies | 4 Barrett butterflies at q = 3329, 8380417, 12289. **Not a transform, not FHE**; in no scheduler slot (the NTT slot is a latency model) | simulated at all three moduli, core and memory path | `make ntt-moduli` |
| Security IP | key vault, mailbox, SHA-256, measurement register, security instructions | proved and, except the key vault, simulated **as separate blocks**; in no build | `make keyvault sha256-stream pcr xsec` |
| GPU engine | Pixelstorm (single-instruction, multiple-thread, SIMT), 2 multiprocessors × 4 warps × 8 lanes, on a HYDRA scratchpad bank | simulated: 14 real kernels leave the bank exactly as Pixelstorm's own model does; malformed launches refused; synthesized for ECP5. The **sixth slot of the system tile**, in simulation: an INT32 matrix multiply is costed and sent to it, INT8 kept off it | `make gpu`, `make systile-gpu` |
| ABI version 2 | a 64-bit header in front of each descriptor: security mode, engine policy (AUTO or a forced engine), context and epoch | simulated in the system tile, against an independent model and end to end: eligibility applied before cost, forced engines honoured, FHE/SE and stale contexts refused with no fallback; proved | `make abi-v2 systile-abi` |
| CPU | Sixfold (64-bit RISC-V, 6 stages), in a HYDRA wrapper with a load port and a done/halt handshake | simulated: all 24 Sixfold programs give the registers, TOHOST value and cycle count of Sixfold's own model; the system tile's CPU slot, chosen for scalar work and kept off the GPU. The slot uses the cached build (Sixfold's instruction and data caches over block memory): it matches the cached model on every program, before and after yosys infers its memories, and maps to ECP5 cells (**synthesis only**, not placed); the flat 64 KiB build, both caches bypassed, is a simulation reference | `make cpu`, `make systile-cpu`, `make cpu-cached cpu-netlist cpu-synth` |
| FHE, SE, mode switching | specifications only | **UNSUPPORTED** in every build | [FHE](docs/security/fhe-profile.md), [SE](docs/security/se-contract.md), [transition](docs/security/mode-transition.md) |

Each of these levels is defined in the [capability matrix](docs/verification/capability-matrix.md), which also
records what is missing.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/progress.dark.svg">
  <img src="docs/img/progress.svg" width="100%" alt="Progress tracker: every milestone per target with its state and the command that proves it">
</picture>

## Project structure

```text
hydra-skywater130/
├── mom/          the scheduler: SPI slave, register map, features, cost engine, select, scoreboard, calibration
├── common/       shared RTL: the dispatch crossbar, pad multiplexer, reset synchroniser
├── engines/      arithmetic engines: tpu/ (systolic array), simd/ (vector lanes), ntt/ (Barrett butterflies)
├── mem/          scratchpad banks and the streamers that feed engines from them
├── sys/          the system tile that wires scheduler, crossbar and engines; ABI version 2; GPU and CPU wrappers
├── sec/          security IP: key vault, mailbox, SHA-256, measurement register (checked, in no build)
├── isa/          the security-instruction unit (Zknh plus a custom extension)
├── dbg/          the JTAG test access port and its clock-domain bridge
├── sky130/       the SkyWater 130 OpenFrame chip top and its pad-level testbench
├── fpga/         board tops, the serial bridge, constraints and per-board build folders
├── plans/        one YAML build plan per FPGA image
├── ext/          submodules: Pixelstorm GPU, Sixfold CPU
├── tt/           the Tiny Tapeout tile (submodule tt/tile) and its formal checks
├── tools/        generators (atlas, README figures, page), host driver, timing and harden tools
├── scripts/      runsim.sh, bootstrap, release, harden ladder, gate-level runs
├── reports/      archived runs: lint, harden logs, audits
└── docs/
    ├── site/     the Silicon Atlas (generated; open index.html)
    ├── atlas/    the atlas's data: blocks, cards, derived builds, recorded traces, layout map,
    │             the routed layout and its gate-level recording (die*.json, die*.bin), the FPGA
    │             image's serial-port run (fpga.json), the two typefaces
    ├── img/      README figures, each in light (.svg) and dark (.dark.svg)
    └── ...       capability matrix, architecture, security scope, bring-up, handoff
```

## Design

The concept is the **mask room**. A photolithography room is lit by an amber safelight, because white light would
expose the resist, and the mask itself is chrome on quartz. So the light theme is the room (warm, nearly
monochrome, with colour kept for things that mean something), the dark theme is the mask, and the die view is
always drawn as a mask, whichever theme you're in.

- **Every colour is a mask layer.** The colours that carry meaning are sky130 layer colours: metal-1 blue for data
  and requests moving, safelight amber for control and decisions, metal-2 violet for compute, diffusion green for
  memory, polysilicon red for security IP. Each comes with a drawn shape (a triangle, a diamond, a square,
  stacked bars, a shield), so colour is never the only cue. In the die view the layers keep their own colours,
  a wire that is high glows amber with a bloom, and a spark marks each net at
  the moment it changes value in the recording, so every sparkle is one real event.
- **One family, two widths.** Ubuntu Sans condensed for headings, at normal width for reading, and Ubuntu Sans
  Mono only for code, signal names and bytes; six text sizes. Both are embedded as small subsets (Ubuntu Font
  Licence, in `docs/atlas/fonts/`), so the page fetches nothing.
- **A reticle for a frame.** The die sits full-bleed behind the story, framed by four alignment marks and a scale
  bar that always tells the truth about size; the step cards ride beside it. Everywhere else, surfaces are
  separated by tone, not lines.
- **Motion with physics, and only where it informs.** The camera rides a critically damped spring, so it settles
  without overshoot, and the same spring tilts the layout into an exploded stack of its real layers; a net that switches flashes and fades with an afterglow (its glow rises with a 45 ms time
  constant and falls with a 260 ms one; the flash fades with 420 ms); a step card arrives with a short exposure wipe, and a big number's fill is exposed the same way as you scroll
  to it; a band of real figures scrolls between sections; the FPGA board leans toward your pointer; controls answer a
  press. Scrolling through
  step 3 scrubs the recorded cycles. With reduced motion on, the camera jumps, nothing flashes, nothing wipes and the band stands still.
- **The data is the picture.** Every rectangle is from the harden's DEF file, every cell's insides from the
  process design kit's GDS, and every glowing wire from a gate-level run of that exact netlist whose pins equal the
  RTL trace in every cycle. A logical box never claims a die position.
- **It holds up when things go wrong.** The layout shows a "developing the mask" state while it unpacks, a plain
  explanation with Tiny Tapeout's still render if WebGL 2 or decompression is missing, and a blocked-by-evidence
  note if no layout was extracted. It works from 320 px to wide desktops, from the keyboard (the explorer takes
  arrows, `+`, `−` and `0`), in light and dark, and without JavaScript, where the steps, the still render and the
  layout as text remain.

The generators own all of this: `tools/atlas_theme.py` (palettes, light, dark and the die), `tools/atlas_site.py`
(the page and the die renderer), `tools/atlas_die.py` (the layout and the gate-level recording),
`tools/atlas_fonts.py` (the typefaces), `tools/gen_readme_*.py` (figures, GIFs, films and these screenshots).
Edit those, never the generated files.

## Verification and evidence

| evidence | establishes | does not establish |
|---|---|---|
| reference-model simulation | agreement on the tested inputs and configuration | exhaustive correctness |
| formal proof | the named property under its stated assumptions | anything wider |
| mutation test | that the named deliberate breaks are caught | that every defect would be |
| recorded trace (atlas) | what one passing run did, cycle by cycle, on hashed sources | anything that run didn't exercise |
| FPGA place and route | mapping and timing for that device and those constraints | that a board works |
| board test | measured behaviour of one image on one board (none yet) | other configurations |
| ASIC reports | the named checks on one exact layout (the tile, v3.17) | fabricated silicon, or the full chip |

`scripts/ci_selftest.sh` breaks the design on purpose and requires each break to fail the build. Every atlas trace
records the test, command, commits, tool versions and the hash of each source it ran. Places where the documents
and the RTL disagree, found while writing the atlas, are listed on its
[Evidence tab](https://normansrule.github.io/hydra-skywater130/#evidence). Tile timing history is in
[timing.json](docs/timing.json), with each run's target and date; don't carry tile area or timing over to the
parent system.

## Documentation

| need | document |
|---|---|
| the interactive atlas | [Silicon Atlas](https://normansrule.github.io/hydra-skywater130/) (or `docs/site/index.html` from disk); its data and tools: [docs/atlas](docs/atlas/README.md) |
| every section of the site | [Overview](https://normansrule.github.io/hydra-skywater130/) · [Architecture](https://normansrule.github.io/hydra-skywater130/#architecture) · [Physical layout](https://normansrule.github.io/hydra-skywater130/#layout) · [Blocks](https://normansrule.github.io/hydra-skywater130/#blocks) · [Demos](https://normansrule.github.io/hydra-skywater130/#demos) · [Tiny Tapeout](https://normansrule.github.io/hydra-skywater130/#tile) · [Boards](https://normansrule.github.io/hydra-skywater130/#boards) · [Build](https://normansrule.github.io/hydra-skywater130/#build) · [Evidence](https://normansrule.github.io/hydra-skywater130/#evidence) |
| your first simulation | [Getting started](docs/GETTING_STARTED.md) |
| commands to test and publish | [Publish and test](docs/PUBLISH_AND_TEST.md) |
| what each part has been shown to do | [Capability matrix](docs/verification/capability-matrix.md) |
| as-built views, IP library, roadmap | [Architecture](docs/ARCHITECTURE.md) |
| datasheets (preliminary) | [scheduler tile](docs/datasheets/HYDRA-TT-A.md), [FPGA images](docs/datasheets/HYDRA-FPGA-EVAL.md) |
| security scope | [threat model](docs/security/threat-model.md), [security plan](docs/SECURITY_PLAN.md) |
| audit findings and their status | [closure table](docs/audit/second-audit-closure.md) |
| design history and reasoning | [Engineering notes](docs/ENGINEERING_NOTES.md) |
| where the work stands and what's next | [Handoff](docs/HANDOFF.md) |
| who maintains it | [MAINTAINERS.md](MAINTAINERS.md) |

## What's next

1. Run the ULX3S scheduler image on a real board and record the result
   ([procedure](docs/bringup/ulx3s-85f.md)).
2. Bring the tile's slew warnings to 0. The v3.17 harden signed off clean with 24 / 24 gate-level tests but left
   12 slew warnings at the slowest corner (v3.16 had 59, v3.12 had 218); the count moves with placement, not only with settings.
3. Move the CPU, GPU and TPU from the system tile into the OpenFrame chip top, then harden the chip.
4. FHE, then SE, each against its written contract.

Contributions should name the affected build and parameters, include a test that fails without the change, and
update the generated evidence. Please don't weaken a test to get a green badge back.

## Licence, provenance and maintainer

Apache 2.0 (see `LICENSE`). Board pin files are not redistributed: each board file records its source URL and
SHA-256, and `tools/import_boards.py` fetches them (see `NOTICE`). The Tiny Tapeout tile, Pixelstorm and Sixfold
are submodules with their own licences. Maintained by [@Normansrule](https://github.com/Normansrule)
([MAINTAINERS.md](MAINTAINERS.md)).
