# HYDRA-130 targets overlay -- one entry point for every check.
#
# Nothing here weakens a test to make it pass. A step that cannot run in this
# environment is absent, not stubbed: tile area (needs LibreLane and the PDK),
# Vivado and Quartus builds, and the TinyTapeout slow-corner read.
SHELL := /bin/bash
# pipefail: recipes like `sby ... | tail -1` and `vvp ... | grep PASS` must fail
# when the tool fails. Without it the pipe returned tail's status, so a missing
# sby, a failed proof or a $fatal testbench all passed `make verify` (found
# 2026-10-06, when sby was absent and verify stayed green on every proof).
.SHELLFLAGS := -o pipefail -c
# Every simulation goes through runsim.sh: sv2v turns $$fatal into $$finish(1),
# which Icarus exits 0 on, so an exit code alone cannot be trusted (audit R5).
SIM := $(CURDIR)/scripts/runsim.sh
# Every converted netlist and simulator executable lives inside THIS checkout
# (audit R5 follow-up, 2026-10-11). They used to share fixed names in /tmp,
# so two checkouts -- or scripts/ci_selftest.sh's broken copy next to the real
# tree -- could run each other's executables.
SIMTMP := $(CURDIR)/build/sim
$(shell mkdir -p $(SIMTMP))
TILE  := tt/tile

.PHONY: status provenance readme-check sha256-stream measure verify all tt asic fpga padmux tile diff harness sky130 tools boards bind mutate area capacity clean check-tile

status:                       ## what is set up, what is not, what to run next
	@./scripts/status.sh

provenance:                   ## which board bitstreams were built from the current sources
	@for d in fpga/build/*/; do grep -q '^provenance:' $$d/Makefile 2>/dev/null || continue; \
	  $(MAKE) -s --no-print-directory -C $$d provenance 2>/dev/null || true; done

verify: check-deps site-check readme-check tt-ready rst-sync-copy tile-shared lint basys3-selftest check-tile cost-mux cost-cal keyvault mailbox sha256 sha256-stream measure pcr selftest xsec jtag jtag-bridge padmux xbar xbar-bound tpu simd ntt ntt-moduli dma dma-simd dma-ntt memboard system systile systile-tpu systile-mem systile-two tile diff harness jtag-harness gpu systile-gpu select-proof abi-v2 systile-abi cpu-quick systile-cpu cpu-uart cpu-rx cpu-spi cpu-pwm cpu-fence cpu-xcompute systile-disp secure-boot systile-boot i2c-gpio sky130 sky130-mcu tools boards bind uart-baud isa-check
	@echo "=== all checks passed ==="

# All three targets from the one source, in one command. Each depends on the
# same tile RTL, so a change that breaks one shows up here rather than three
# weeks later in whichever target you were not looking at.
all: tt asic fpga
	@echo "=== TinyTapeout, sky130 chip and FPGA all built and checked ==="

tt: tile area              ## TinyTapeout: the tile's tests and its cell area
asic: sky130               ## sky130 chip: the OpenFrame wrapper, through its pads
fpga:                      ## FPGA: place, route and pack the recommended board
	python3 tools/hydra_bind.py build --plan plans/ecp5-evn.yaml
	python3 tools/hydra_bind.py build --plan plans/ecp5-evn-sys.yaml
	python3 tools/hydra_bind.py build --plan plans/ecp5-evn-tpu.yaml
	python3 tools/hydra_bind.py build --plan plans/ecp5-evn-two.yaml
	python3 tools/hydra_bind.py build --plan plans/ecp5-evn-mem.yaml
	$(MAKE) -C fpga/build/ecp5-evn
	$(MAKE) -C fpga/build/ecp5-evn-sys
	$(MAKE) -C fpga/build/ecp5-evn-tpu
	$(MAKE) -C fpga/build/ecp5-evn-two
	$(MAKE) -C fpga/build/ecp5-evn-mem
	@grep -E "Max frequency" fpga/build/ecp5-evn*/*.log 2>/dev/null | tail -4 || true

check-tile:
	@test -f $(TILE)/src/project.v || { \
	  echo "tt/tile is empty. Run ./scripts/setup-tile.sh first."; exit 1; }
	@test -f fpga/vendor_refs/icebreaker.pcf || { \
	  echo "vendor pin files missing. Run: python3 tools/import_boards.py fetch"; exit 1; }

jtag:                         ## test access port against a model of IEEE 1149.1
	python3 dbg/tb/jtag_model.py > /dev/null
	sv2v dbg/rtl/hydra_jtag_tap.sv dbg/tb/tb_jtag_tap.sv > $(SIMTMP)/hydra_jtag.v
	iverilog -g2012 -o $(SIMTMP)/hydra_jtag $(SIMTMP)/hydra_jtag.v
	@$(SIM) --show 'PASS|FAIL' -- vvp -n $(SIMTMP)/hydra_jtag
	cd dbg && sv2v --define=FORMAL -E Assert rtl/hydra_jtag_tap.sv > formal/jtag_tap_sv2v.v
	cd dbg/formal && sby -f jtag_tap.sby prove | tail -1
	cd dbg/formal && sby -f jtag_tap.sby cover | tail -1

jtag-bridge:                  ## the test port's clock crossing into the register map
	sv2v dbg/rtl/hydra_jtag_bridge.sv dbg/tb/tb_jtag_bridge.sv > $(SIMTMP)/hydra_jbr.v
	iverilog -g2012 -o $(SIMTMP)/hydra_jbr $(SIMTMP)/hydra_jbr.v
	@$(SIM) --show 'PASS|FAIL' -- vvp -n $(SIMTMP)/hydra_jbr
	@python3 dbg/formal/cdc_check.py

xsec:                         ## security instructions: Zknh + Xhydrasec, vectors and proofs
	python3 isa/tb/xsec_model.py > /dev/null
	sv2v isa/rtl/hydra_xsec_unit.sv > $(SIMTMP)/hydra_xsec.v
	iverilog -g2012 -o $(SIMTMP)/hydra_xsec $(SIMTMP)/hydra_xsec.v isa/tb/tb_xsec_unit.sv
	@$(SIM) --show 'PASS|FAIL' -- vvp -n $(SIMTMP)/hydra_xsec
	cd isa && sv2v --define=FORMAL -E Assert rtl/hydra_xsec_unit.sv \
	  ../sec/rtl/hydra_key_vault.sv formal/xsec_ni.sv > formal/xsec_sv2v.v
	cd isa/formal && sby -f xsec.sby priv | tail -1
	cd isa/formal && sby -f xsec.sby ni | tail -1
	cd isa/formal && sby -f xsec.sby ni_full | tail -1

sync-tile:                    ## copy the VERIFIED tile into ~/src/tinytapeout-hydra and prove it by hash
	./scripts/sync-tile.sh

# The tile carries its own copy of hydra_rst_sync because the tile repository
# must build on its own. The formally verified original is common/rtl. Two
# copies of one module drift silently, so verification refuses to pass unless
# they are byte-identical. (Session 2026-10-02: adding the copy also broke the
# full-chip build, which named both -- caught by release.sh, not before.)
rst-sync-copy:                ## the tile's reset synchroniser is the verified one, byte for byte
	@cmp -s common/rtl/hydra_rst_sync.sv tt/tile/src/rtl/hydra_rst_sync.sv \
	  && echo "PASS rst-sync-copy: tile copy identical to the verified common/rtl original" \
	  || { echo "FAIL rst-sync-copy: tt/tile/src/rtl/hydra_rst_sync.sv differs from common/rtl"; exit 1; }

# The chip's dispatcher (mom/) and the research tile (tt/tile) are separate
# designs since 2026-10-09: the tile dropped the serial pins, half the tags and
# the descriptor readback. The cost model, scoreboard and calibration are still
# the SAME modules, and every chip-side check (system, systile, cost-mux, the
# SPI proof) verifies them only for the tile if the copies have not drifted.
# hydra_tt_regs.sv is the one module that differs, on purpose.
TILE_SHARED := hydra_tt_spi mom_pkg mom_features mom_param_rom mom_cost_engine \
               mom_calibrate mom_select mom_scoreboard mom_top
tile-shared:                  ## the tile's dispatcher modules are the chip's, byte for byte
	@bad=0; for m in $(TILE_SHARED); do \
	  cmp -s mom/rtl/$$m.sv tt/tile/src/rtl/$$m.sv || { echo "FAIL tile-shared: $$m.sv differs between mom/rtl and tt/tile/src/rtl"; bad=1; }; \
	done; [ $$bad = 0 ] && echo "PASS tile-shared: $(words $(TILE_SHARED)) dispatcher modules identical in chip and tile"

tile-gl:                      ## the tile tests on the HARDENED netlist (needs a harden and the PDK)
	./scripts/tile-gl.sh $(or $(RUN),$(HOME)/src/tinytapeout-hydra)

render-layout:                ## render the hardened tile into both READMEs' docs/img/layout.png
	./scripts/render-layout.sh $(or $(RUN),$(HOME)/src/tinytapeout-hydra)
	@mkdir -p docs/site/media && cp docs/img/layout.png docs/site/media/layout.png

slew-report:                  ## group slew/capacitance warnings by net and name each driver
	python3 tools/slew_report.py $(or $(RUN),$(HOME)/src/tinytapeout-hydra)

harden:                       ## harden the tile unattended: tries each configuration, stops a stalled one
	python3 tools/harden_ladder.py $(or $(RUN),$(HOME)/src/tinytapeout-hydra) $(ARGS)

drt-progress:                 ## is a harden's detailed routing converging? (safe while it runs)
	python3 tools/drt_progress.py $(or $(RUN),$(HOME)/src/tinytapeout-hydra)

critical-paths:               ## classify the failing timing paths of a harden run (run in the hardening checkout)
	python3 tools/critical_paths.py $(or $(RUN),$(HOME)/src/tinytapeout-hydra)

tt-ready:                     ## is the tile ready for the next shuttle? (fast checks)
	python3 tools/tt_ready.py

tt-ready-full:                ## the same, plus synthesis and the tile tests
	python3 tools/tt_ready.py --full

basys3-selftest:              ## Basys 3 bring-up image: banner, hex display, 16 LEDs, 5 buttons
	sv2v fpga/rtl/hydra_fpga_uart_rx.sv fpga/rtl/hydra_fpga_uart_tx.sv fpga/rtl/hydra_fpga_selftest.sv \
	  fpga/rtl/hydra_basys3_selftest.sv > $(SIMTMP)/hydra_b3.v
	iverilog -g2012 -o $(SIMTMP)/hydra_b3 $(SIMTMP)/hydra_b3.v fpga/tb_basys3_selftest.sv
	@$(SIM) --show 'PASS|FAIL' -- vvp -n $(SIMTMP)/hydra_b3
	@python3 tools/gen_basys3_xdc.py fpga/rtl/hydra_basys3_selftest.sv \
	  fpga/build/basys3-selftest/hydra_basys3_selftest.xdc

basys3-bit:                   ## build the Basys 3 bitstream with Vivado
	vivado -mode batch -nojournal -nolog -source fpga/build/basys3-selftest/build.tcl

flash-basys3:                 ## load the Basys 3 bring-up image (volatile)
	openFPGALoader -b basys3 fpga/build/basys3-selftest/hydra_basys3_selftest.bit

selftest:                     ## board bring-up image: sweep, switches, pattern, serial
	sv2v fpga/rtl/hydra_fpga_uart_rx.sv fpga/rtl/hydra_fpga_uart_tx.sv fpga/rtl/hydra_fpga_selftest.sv > $(SIMTMP)/hydra_selftest.v
	iverilog -g2012 -o $(SIMTMP)/hydra_selftest $(SIMTMP)/hydra_selftest.v fpga/tb_fpga_selftest.sv
	@$(SIM) --show 'PASS|FAIL' -- vvp -n $(SIMTMP)/hydra_selftest

selftest-bit:                 ## build the bring-up bitstream for the ECP5 evaluation board
	python3 tools/hydra_bind.py build --plan plans/ecp5-evn-selftest.yaml
	$(MAKE) -C fpga/build/ecp5-evn-selftest

flash-selftest:               ## load the bring-up image into the FPGA (volatile)
	# Needs the board attached to WSL first: see docs/FPGA_BRINGUP.md step 3.
	openFPGALoader -b ecp5_evn fpga/build/ecp5-evn-selftest/hydra_ecp5_evn_selftest.bit

pcr:                          ## measurement register: extend-only, chain checked against hashlib
	python3 sec/tb/pcr_model.py > /dev/null
	sv2v sec/rtl/hydra_sha256.sv sec/rtl/hydra_pcr.sv sec/tb/tb_pcr.sv > $(SIMTMP)/hydra_pcr.v
	iverilog -g2012 -o $(SIMTMP)/hydra_pcr $(SIMTMP)/hydra_pcr.v
	@$(SIM) --show 'PASS|FAIL' -- vvp -n $(SIMTMP)/hydra_pcr
	cd sec && sv2v --define=FORMAL -E Assert rtl/hydra_sha256.sv rtl/hydra_pcr.sv > formal/pcr_sv2v.v
	cd sec/formal && sby -f pcr.sby prove | tail -1

sha256:                       ## hash engine against hashlib, an outside reference
	python3 sec/tb/sha256_model.py > /dev/null
	sv2v sec/rtl/hydra_sha256.sv sec/tb/tb_sha256.sv > $(SIMTMP)/hydra_sha.v
	iverilog -g2012 -o $(SIMTMP)/hydra_sha $(SIMTMP)/hydra_sha.v
	@$(SIM) --show 'PASS|FAIL' -- vvp -n $(SIMTMP)/hydra_sha

sha256-stream:                ## SHA-256 padded in hardware: 140 lengths vs hashlib, padding proved
	python3 sec/tb/sha256_stream_model.py > /dev/null
	sv2v sec/rtl/hydra_sha256.sv sec/rtl/hydra_sha256_stream.sv sec/tb/tb_sha256_stream.sv > $(SIMTMP)/hydra_sha_stream.v
	iverilog -g2012 -o $(SIMTMP)/hydra_sha_stream $(SIMTMP)/hydra_sha_stream.v
	@$(SIM) --show 'PASS|FAIL' -- vvp -n $(SIMTMP)/hydra_sha_stream
	cd sec && sv2v --define=FORMAL -E Assert rtl/hydra_sha256_stream.sv > formal/sha256_stream_sv2v.v
	cd sec/formal && sby -f sha256_stream.sby prove | tail -1
	cd sec/formal && sby -f sha256_stream.sby blocks | tail -1
	cd sec/formal && sby -f sha256_stream.sby cover | tail -1

measure:                      ## image bytes -> SHA-256 -> PCR on one core: vs hashlib, plus proof
	python3 sec/tb/measure_model.py > /dev/null
	sv2v sec/rtl/hydra_sha256.sv sec/rtl/hydra_sha256_stream.sv \
	  sec/rtl/hydra_measure.sv sec/tb/tb_measure.sv > $(SIMTMP)/hydra_measure.v
	iverilog -g2012 -o $(SIMTMP)/hydra_measure $(SIMTMP)/hydra_measure.v
	@$(SIM) --show 'PASS|FAIL' -- vvp -n $(SIMTMP)/hydra_measure
	cd sec && sv2v --define=FORMAL -E Assert rtl/hydra_sha256_stream.sv rtl/hydra_measure.sv > formal/measure_sv2v.v
	cd sec/formal && sby -f measure.sby prove | tail -1
	cd sec/formal && sby -f measure.sby cover | tail -1

mailbox:                      ## Caliptra-style mailbox: lock discipline and protocol enforcement
	sv2v sec/rtl/hydra_mailbox.sv sec/tb/tb_mailbox.sv > $(SIMTMP)/hydra_mbox.v
	iverilog -g2012 -o $(SIMTMP)/hydra_mbox $(SIMTMP)/hydra_mbox.v
	@$(SIM) --show 'PASS|FAIL' -- vvp -n $(SIMTMP)/hydra_mbox
	cd sec && sv2v --define=FORMAL -E Assert rtl/hydra_mailbox.sv > formal/mailbox_sv2v.v
	cd sec/formal && sby -f mailbox.sby prove | tail -1
	cd sec/formal && sby -f mailbox.sby cover | tail -1

keyvault:                     ## key vault: invariants, and no key bit reaches the host port
	cd sec && sv2v --define=FORMAL -E Assert rtl/hydra_key_vault.sv \
	  formal/key_vault_ni.sv > formal/key_vault_sv2v.v
	cd sec/formal && sby -f key_vault.sby prove | tail -1
	cd sec/formal && sby -f key_vault.sby ni | tail -1
	cd sec/formal && sby -f key_vault.sby ni_full | tail -1
	cd sec/formal && sby -f key_vault.sby cover | tail -1

padmux:                       ## model comparison + formal proofs
	cd common/tb && python3 padmux_model.py padmux_vectors.hex 20000 1 && \
	  iverilog -g2012 -o $(SIMTMP)/tb_padmux ../rtl/hydra_padmux.sv tb_hydra_padmux.sv && \
	  $(SIM) --tail 1 -- vvp -n $(SIMTMP)/tb_padmux
	cd common/formal && sby -f hydra_padmux.sby prove | tail -1 && \
	  sby -f hydra_rst_sync.sby prove | tail -1
	cd tt/formal && sby -f hydra_tt_spi.sby prove | tail -1

tile:                         ## the research tile's cocotb suite (22 tests, register map)
	# Regenerate to a TEMPORARY file and compare, rather than overwriting
	# project.v and asking git whether it changed. The git form failed for
	# any uncommitted work -- including work that was perfectly consistent --
	# and it passed trivially when the target had just rewritten the file it
	# was about to check. What matters is that the project.v in the tree
	# matches its sources, which is what this compares.
	@cd $(TILE)/src && bash regen.sh > $(SIMTMP)/tt_project_regen.v
	@diff -q $(TILE)/src/project.v $(SIMTMP)/tt_project_regen.v > /dev/null || \
	  { echo "project.v differs from its sources -- run: cd $(TILE)/src && ./regen.sh > project.v"; exit 1; }
	cd $(TILE)/test && rm -rf sim_build && $(MAKE) -s 2>&1 | grep -E "TESTS=|FAIL"

bootstrap:                    ## fresh checkout: fetch vendor files, then check the toolchain
	# `make verify` fails on a fresh clone with "vendor pin files missing":
	# the board pin definitions are fetched from their upstream projects
	# rather than copied into this repository, so the provenance check has
	# something to compare against. This does that, then reports what else
	# the machine is missing.
	python3 tools/import_boards.py fetch
	@./scripts/doctor.sh

doctor:                       ## does this machine have the tools? (run from anywhere)
	@./scripts/doctor.sh

release:                      ## verify, then push both repos in the right order (MSG="...")
	@test -n "$(MSG)" || (echo 'release: give a message, e.g. make release MSG="what changed"'; false)
	./scripts/release.sh -m "$(MSG)"

release-dry:                  ## show exactly what release would do
	./scripts/release.sh -m "$(or $(MSG),dry run)" --dry-run

readme-art:                   ## regenerate every README figure from the repository's data
	python3 tools/gen_readme_art.py
	python3 tools/gen_readme_hero.py
	python3 tools/gen_readme_visuals.py
	python3 tools/gen_readme_gifs.py

readme-shots:                 ## screenshots of the atlas page for both READMEs (headless Chromium; not part of readme-check)
	python3 tools/gen_readme_shots.py

readme-check:                 ## lead figures current; every README number matches its source
	@python3 tools/gen_readme_hero.py --check
	@python3 tools/gen_readme_visuals.py --check
	@python3 tools/gen_readme_gifs.py --check
	@python3 tools/check_readme_facts.py
	@python3 tools/atlas_boards.py --check
	@python3 tools/atlas_mfg.py --check
	@python3 tools/atlas_ttfit.py --check
	@python3 tools/atlas_blueprint.py --check

site:                         ## regenerate the project page and the architecture diagram
	python3 tools/gen_site.py

site-check:                   ## the page and diagram still match the repository (writes nothing)
	@python3 tools/gen_site.py --check
	@python3 tools/atlas_lens.py --check
	@python3 -m pytest tools/test_atlas_lens.py tools/test_atlas_blueprint.py tools/test_atlas_mfg.py -q -p no:cacheprovider

atlas:                        ## the atlas data: what each build elaborates, every trace re-recorded from passing tests
	python3 tools/atlas_derive.py
	python3 tools/atlas_traces.py
	python3 tools/atlas_fpga.py
	python3 tools/gen_site.py

atlas-physical:               ## map a hardened run's placed cells to RTL instances (RUN= run dir, LADDER= its id)
	python3 tools/atlas_physical.py $(or $(RUN),$(HOME)/src/tinytapeout-hydra/runs/wokwi) $(if $(LADDER),--ladder $(LADDER)) $(if $(NOTE),--note "$(NOTE)")
	python3 tools/gen_site.py

atlas-fpga:                   ## the FPGA memory image driven through its serial port, recorded for the page (make memboard)
	python3 tools/atlas_fpga.py
	python3 tools/gen_site.py

atlas-die:                    ## the routed layout and a gate-level recording of one decision, for the die view (RUN= run dir)
	python3 tools/atlas_die.py layout $(or $(RUN),$(HOME)/src/tinytapeout-hydra/runs/wokwi)
	python3 tools/atlas_die.py gl $(or $(RUN),$(HOME)/src/tinytapeout-hydra/runs/wokwi)
	python3 tools/gen_site.py

atlas-flow:                   ## one harden run, step by step, from its own logs (RUN= run dir, LABEL= what it is)
	python3 tools/atlas_flow.py $(or $(RUN),$(HOME)/src/tinytapeout-hydra/runs/wokwi) --label "$(or $(LABEL),the last harden)"
	python3 tools/gen_site.py

cost-cal:                     ## cost and calibration arithmetic against exact products (MODEL-01/02)
	sv2v mom/rtl/mom_pkg.sv mom/rtl/mom_cost_engine.sv mom/rtl/mom_calibrate.sv \
	  tt/tb/tb_cost_cal.sv > $(SIMTMP)/hydra_cost_cal.v
	iverilog -g2012 -o $(SIMTMP)/hydra_cost_cal $(SIMTMP)/hydra_cost_cal.v
	$(SIM) --show '^(PASS|FAIL|MODEL)' -- vvp -n $(SIMTMP)/hydra_cost_cal

cost-mux:                     ## the shared cost engine decides what the parallel one decides
	cd tt && sv2v --define=HYDRA_COST_SHARED="1'b1" ../mom/rtl/*.sv tb/tb_cost_trace.sv \
	  > $(SIMTMP)/ct_s.v && iverilog -g2012 -o $(SIMTMP)/ct_s $(SIMTMP)/ct_s.v && \
	  $(SIM) --expect '^END' --tail 0 -- vvp -n $(SIMTMP)/ct_s && vvp -n $(SIMTMP)/ct_s | grep -E '^(D|U|END)' > $(SIMTMP)/ct_s.txt
	cd tt && sv2v --define=HYDRA_COST_SHARED="1'b0" ../mom/rtl/*.sv tb/tb_cost_trace.sv \
	  > $(SIMTMP)/ct_p.v && iverilog -g2012 -o $(SIMTMP)/ct_p $(SIMTMP)/ct_p.v && \
	  $(SIM) --expect '^END' --tail 0 -- vvp -n $(SIMTMP)/ct_p && vvp -n $(SIMTMP)/ct_p | grep -E '^(D|U|END)' > $(SIMTMP)/ct_p.txt
	@diff -q $(SIMTMP)/ct_s.txt $(SIMTMP)/ct_p.txt > /dev/null \
	  && echo "PASS cost-mux: $$(wc -l < $(SIMTMP)/ct_s.txt) decisions identical to the parallel build" \
	  || (echo "FAIL cost-mux: the two builds disagree"; diff $(SIMTMP)/ct_s.txt $(SIMTMP)/ct_p.txt | head; false)

abi-v2:                       ## descriptor ABI version 2: refusals and eligibility against an independent model, plus proofs
	python3 sys/tb/abi_v2_model.py $(SIMTMP)/abi_v2_vectors.txt 4000
	sv2v mom/rtl/mom_pkg.sv sys/rtl/hydra_abi_v2.sv sys/tb/tb_abi_v2.sv > $(SIMTMP)/hydra_abi_v2.v
	iverilog -g2012 -o $(SIMTMP)/hydra_abi_v2 $(SIMTMP)/hydra_abi_v2.v
	$(SIM) --tail 1 -- vvp -n $(SIMTMP)/hydra_abi_v2 +vec=$(SIMTMP)/abi_v2_vectors.txt
	cd sys && sv2v --define=FORMAL -E Assert ../mom/rtl/mom_pkg.sv rtl/hydra_abi_v2.sv > formal/hydra_abi_v2_sv2v.v
	cd sys/formal && sby -f hydra_abi_v2.sby | tail -1

select-proof:                 ## the engine selector is valid, minimal and tie-breaks low, at 5 and 6 slots
	cd mom && sv2v --define=FORMAL -E Assert rtl/mom_pkg.sv rtl/mom_select.sv > formal/mom_select_sv2v.v
	cd mom/formal && sby -f mom_select.sby n5 | tail -1
	cd mom/formal && sby -f mom_select.sby n6 | tail -1

mom-mutate:                   ## put each SkyWater 130 audit fix in the dispatcher back; its test must fail
	python3 tools/mutate_mom.py

cost-mux-mutate:              ## break the sequencer five ways
	python3 tools/mutate_cost_mux.py

diff:                         ## v2 legacy is v1, pin for pin
	cd tt && sv2v --define=HYDRA_COST_SHARED="1'b0" \
	  ../mom/rtl/*.sv ../mom/hydra_mom_pins.sv ../common/rtl/hydra_rst_sync.sv rtl/tt_um_hydra_mom_v1.sv \
	  > $(SIMTMP)/hydra_diff.v && \
	  iverilog -g2012 -o $(SIMTMP)/hydra_diff $(SIMTMP)/hydra_diff.v tb/tb_v1_v2_diff.sv && \
	  $(SIM) --tail 2 -- vvp -n $(SIMTMP)/hydra_diff

SIXFOLD := ext/sixfold-cpu
SIXFOLD_RTL = $(filter-out %Riscv64_top.sv %Scratchpad_Memory.sv %Instruction_Cache.sv %Data_Cache.sv, \
                $(addprefix $(SIXFOLD)/,$(shell cat $(SIXFOLD)/src/sources.f 2>/dev/null)))
cpu-quick:                    ## the CPU wrapper on one program plus every refusal (what the mutation suite runs)
	@test -f $(SIXFOLD)/src/Riscv64.sv || { echo "FAIL cpu-quick: $(SIXFOLD) missing"; exit 1; }
	rm -rf $(SIMTMP)/cpuvec_q && node tools/cpu_vectors.mjs $(SIXFOLD) $(SIMTMP)/cpuvec_q > /dev/null
	iverilog -g2012 -o $(SIMTMP)/hydra_cpu_q $(SIXFOLD_RTL) sys/rtl/hydra_engine_cpu.sv sys/tb/tb_hydra_engine_cpu.sv 2>&1 | \
	  { grep -v -e 'sorry: constant selects' || true; }
	$(SIM) --tail 2 -- vvp -n $(SIMTMP)/hydra_cpu_q +dir=$(SIMTMP)/cpuvec_q/05_fibonacci +neg

SIXFOLD_CACHED_RTL = $(filter-out %Riscv64_top.sv %Scratchpad_Memory.sv, \
                       $(addprefix $(SIXFOLD)/,$(shell cat $(SIXFOLD)/src/sources.f 2>/dev/null))) \
                     $(SIXFOLD)/fpga/rtl/Main_Memory.sv
cpu-cached:                   ## the synthesizable CPU build (Sixfold's caches + block memory): every program vs the model with caches
	@test -f $(SIXFOLD)/src/Riscv64.sv || { echo "FAIL cpu-cached: $(SIXFOLD) missing"; exit 1; }
	rm -rf $(SIMTMP)/cpuvec_c && node tools/cpu_vectors.mjs $(SIXFOLD) $(SIMTMP)/cpuvec_c > /dev/null
	iverilog -g2012 -Ptb_hydra_engine_cpu.CACHED=1 -o $(SIMTMP)/hydra_cpu_c $(SIXFOLD_CACHED_RTL) \
	  sys/rtl/hydra_engine_cpu.sv sys/tb/tb_hydra_engine_cpu.sv 2>&1 | { grep -v -e 'sorry: constant selects' || true; }
	$(SIM) --tail 2 -- vvp -n $(SIMTMP)/hydra_cpu_c +dir=$(SIMTMP)/cpuvec_c/05_fibonacci +neg
	@n=0; while read -r p; do \
	  RUNSIM_TIMEOUT=7200 $(SIM) --tail 1 --show '^PASS' -- vvp -n $(SIMTMP)/hydra_cpu_c +dir=$(SIMTMP)/cpuvec_c/$$p || exit 1; \
	  n=$$((n+1)); done < $(SIMTMP)/cpuvec_c/programs.txt; \
	  echo "PASS cpu-cached: $$n Sixfold programs on its caches and block memory give the cached model's registers, TOHOST and cycle count"

# (The CPU loops allow 7,200 s a program since v71: 25_pixel_blend (66,680 cycles, run twice) took more
# than 2,400 s on the flat build, 2026-11-25. Before that they allowed 2,400 s: 22_multitasking took 859 s on the
# cached build on a loaded machine, 2026-11-09, close to runsim's 900 s default.)
# The chip's CPU memory: SkyWater 130 OpenRAM macros, simulated with the PDK's
# own Verilog model of the macro. MEM=65536 (32 macros) must match Sixfold's
# cached model cycle for cycle; MEM=16384 (8 macros, the chip's size) mirrors
# the 64 KiB space and must give the same answers.
# Without a PDK (the GitHub runner), make sram-model fetches the same file from the
# macro's own repository at a pinned commit and checks its hash; it is byte for byte the
# PDK's copy (sha256 checked against ciel's sky130A, 2026-11-04).
SRAM_MODEL_URL = https://raw.githubusercontent.com/efabless/sky130_sram_macros/ebfbf5775c8cd433ad38a4d825e46c2275231511/sky130_sram_2kbyte_1rw1r_32x512_8/sky130_sram_2kbyte_1rw1r_32x512_8.v
SRAM_MODEL_SHA = 2712357fbc3d1ee3343c4bcb7d630de92ca87d869fb5d50d1d3cea967f288208
SRAM_V = $(firstword $(wildcard $(PDK_ROOT)/ciel/sky130/versions/*/sky130A/libs.ref/sky130_sram_macros/verilog/sky130_sram_2kbyte_1rw1r_32x512_8.v) \
                     $(wildcard build/ext/sky130_sram_2kbyte_1rw1r_32x512_8.v))
sram-model:                   ## fetch the SkyWater 130 SRAM macro's Verilog model when there is no PDK (CI)
	@mkdir -p build/ext
	curl -fsSL -o build/ext/sky130_sram_2kbyte_1rw1r_32x512_8.v $(SRAM_MODEL_URL)
	@echo "$(SRAM_MODEL_SHA)  build/ext/sky130_sram_2kbyte_1rw1r_32x512_8.v" | sha256sum -c - || { rm -f build/ext/sky130_sram_2kbyte_1rw1r_32x512_8.v; exit 1; }

MEM ?= 65536
CSETS ?= 64
cpu-xcompute:                 ## the packed compute instructions (Sixfold's xcompute group): HYDRA's hydra_xcompute.s, hand-worked edge lanes, on the flat, cached and SRAM builds
	@test -f $(SIXFOLD)/src/Custom_Unit.sv || { echo "FAIL cpu-xcompute: $(SIXFOLD) has no packed instructions (Sixfold before 81e447d)"; exit 1; }
	@test -n "$(SRAM_V)" || { echo "FAIL cpu-xcompute: the sky130 SRAM macro model is missing (make sram-model)"; exit 1; }
	rm -rf $(SIMTMP)/cpuvec_x && node tools/cpu_vectors.mjs $(SIXFOLD) $(SIMTMP)/cpuvec_x sys/tb/programs/hydra_xcompute.s > /dev/null
	@r=$(SIMTMP)/cpuvec_x/hydra_xcompute/regs.txt; \
	  test "$$(sed -n 11p $$r) $$(sed -n 12p $$r) $$(sed -n 13p $$r)" = "0000000000000000 ffffff0103050709 8080800102030405" || \
	  { echo "FAIL cpu-xcompute: Sixfold's model does not give the hand-worked lanes (a0 a1 a2 = $$(sed -n 11,13p $$r | tr '\n' ' '))"; exit 1; }
	iverilog -g2012 -o $(SIMTMP)/hydra_cpu_x $(SIXFOLD_RTL) sys/rtl/hydra_engine_cpu.sv sys/tb/tb_hydra_engine_cpu.sv 2>&1 | \
	  { grep -v -e 'sorry: constant selects' -e 'unique0 qualities' || true; }
	$(SIM) --tail 1 --show '^PASS' -- vvp -n $(SIMTMP)/hydra_cpu_x +dir=$(SIMTMP)/cpuvec_x/hydra_xcompute
	iverilog -g2012 -Ptb_hydra_engine_cpu.CACHED=1 -o $(SIMTMP)/hydra_cpu_xc $(SIXFOLD_CACHED_RTL) \
	  sys/rtl/hydra_engine_cpu.sv sys/tb/tb_hydra_engine_cpu.sv 2>&1 | { grep -v -e 'sorry: constant selects' -e 'unique0 qualities' || true; }
	$(SIM) --tail 1 --show '^PASS' -- vvp -n $(SIMTMP)/hydra_cpu_xc +dir=$(SIMTMP)/cpuvec_x/hydra_xcompute
	iverilog -g2012 -Ptb_hydra_engine_cpu.CACHED=1 -Ptb_hydra_engine_cpu.SRAM=1 -Ptb_hydra_engine_cpu.MEM_BYTES=$(MEM) -Ptb_hydra_engine_cpu.CACHE_SETS=$(CSETS) \
	  -o $(SIMTMP)/hydra_cpu_xs $(SIXFOLD_CACHED_RTL) sys/tb/timescale_1ns.v $(SRAM_V) sys/rtl/hydra_cpu_sram.sv \
	  sys/rtl/hydra_engine_cpu.sv sys/tb/tb_hydra_engine_cpu.sv 2>&1 | { grep -v -e 'sorry: constant selects' -e 'unique0 qualities' || true; }
	$(SIM) --tail 1 --show '^PASS' -- vvp -n $(SIMTMP)/hydra_cpu_xs +dir=$(SIMTMP)/cpuvec_x/hydra_xcompute
	@echo "PASS cpu-xcompute: paddus.b and pavgu.b on overflowing, zero and small lanes equal the hand-worked words in Sixfold's model, and the flat, cached and SkyWater 130 SRAM builds give the model's registers (25_pixel_blend, 2048 pixels, runs in make cpu, cpu-cached and cpu-sram)"

cpu-fence:                    ## fence.i (Zifencei): Sixfold's tests/fence_i.s rewrites cached code; flat, cached and SRAM builds must run the new words
	@test -f $(SIXFOLD)/tests/fence_i.s || { echo "FAIL cpu-fence: $(SIXFOLD)/tests/fence_i.s missing (Sixfold before Zifencei)"; exit 1; }
	@test -n "$(SRAM_V)" || { echo "FAIL cpu-fence: the sky130 SRAM macro model is missing (make sram-model)"; exit 1; }
	rm -rf $(SIMTMP)/cpuvec_f && node tools/cpu_vectors.mjs $(SIXFOLD) $(SIMTMP)/cpuvec_f $(SIXFOLD)/tests/fence_i.s > /dev/null
	@test "$$(sed -n 11p $(SIMTMP)/cpuvec_f/fence_i/regs.txt)" = "00000000000010e3" || { echo "FAIL cpu-fence: Sixfold's model does not give a0 = 4323"; exit 1; }
	iverilog -g2012 -o $(SIMTMP)/hydra_cpu_f $(SIXFOLD_RTL) sys/rtl/hydra_engine_cpu.sv sys/tb/tb_hydra_engine_cpu.sv 2>&1 | \
	  { grep -v -e 'sorry: constant selects' || true; }
	$(SIM) --tail 1 --show '^PASS' -- vvp -n $(SIMTMP)/hydra_cpu_f +dir=$(SIMTMP)/cpuvec_f/fence_i
	iverilog -g2012 -Ptb_hydra_engine_cpu.CACHED=1 -o $(SIMTMP)/hydra_cpu_fc $(SIXFOLD_CACHED_RTL) \
	  sys/rtl/hydra_engine_cpu.sv sys/tb/tb_hydra_engine_cpu.sv 2>&1 | { grep -v -e 'sorry: constant selects' || true; }
	$(SIM) --tail 1 --show '^PASS' -- vvp -n $(SIMTMP)/hydra_cpu_fc +dir=$(SIMTMP)/cpuvec_f/fence_i
	iverilog -g2012 -Ptb_hydra_engine_cpu.CACHED=1 -Ptb_hydra_engine_cpu.SRAM=1 -Ptb_hydra_engine_cpu.MEM_BYTES=$(MEM) -Ptb_hydra_engine_cpu.CACHE_SETS=$(CSETS) \
	  -o $(SIMTMP)/hydra_cpu_fs $(SIXFOLD_CACHED_RTL) sys/tb/timescale_1ns.v $(SRAM_V) sys/rtl/hydra_cpu_sram.sv \
	  sys/rtl/hydra_engine_cpu.sv sys/tb/tb_hydra_engine_cpu.sv 2>&1 | { grep -v -e 'sorry: constant selects' || true; }
	$(SIM) --tail 1 --show '^PASS' -- vvp -n $(SIMTMP)/hydra_cpu_fs +dir=$(SIMTMP)/cpuvec_f/fence_i
	@echo "PASS cpu-fence: Sixfold's fence_i (cached loop body, the instruction behind fence.i, a learned jump rewritten; a0 = 4323) gives the model's registers on the flat, cached and SkyWater 130 SRAM builds"

cpu-riscv-tests:              ## the official riscv-tests (RV64I, M, Zba, Zbb, Zbs) on the CPU slot: flat, cached and SRAM builds vs Sixfold's model
	@command -v riscv64-unknown-elf-gcc > /dev/null || command -v riscv64-linux-gnu-gcc > /dev/null || { echo "FAIL cpu-riscv-tests: no RISC-V GCC (apt install gcc-riscv64-unknown-elf)"; exit 1; }
	@test -f $(SIXFOLD)/tools/riscv_tests.mjs || { echo "FAIL cpu-riscv-tests: $(SIXFOLD) has no tools/riscv_tests.mjs (Sixfold before 81e447d)"; exit 1; }
	@test -n "$(SRAM_V)" || { echo "FAIL cpu-riscv-tests: the sky130 SRAM macro model is missing (make sram-model)"; exit 1; }
	cd $(SIXFOLD) && node tools/riscv_tests.mjs --no-rtl > $(SIMTMP)/riscv_tests_model.log 2>&1 || { tail -20 $(SIMTMP)/riscv_tests_model.log; echo "FAIL cpu-riscv-tests: Sixfold's own riscv-tests run (model) failed"; exit 1; }
	rm -rf $(SIMTMP)/cpuvec_rt && node tools/cpu_vectors.mjs $(SIXFOLD) $(SIMTMP)/cpuvec_rt --images=$(SIXFOLD)/build/riscv-tests > $(SIMTMP)/cpuvec_rt.log
	iverilog -g2012 -o $(SIMTMP)/hydra_cpu_rt $(SIXFOLD_RTL) sys/rtl/hydra_engine_cpu.sv sys/tb/tb_hydra_engine_cpu.sv 2>&1 | \
	  { grep -v -e 'sorry: constant selects' -e 'unique0 qualities' || true; }
	iverilog -g2012 -Ptb_hydra_engine_cpu.CACHED=1 -o $(SIMTMP)/hydra_cpu_rtc $(SIXFOLD_CACHED_RTL) \
	  sys/rtl/hydra_engine_cpu.sv sys/tb/tb_hydra_engine_cpu.sv 2>&1 | { grep -v -e 'sorry: constant selects' -e 'unique0 qualities' || true; }
	iverilog -g2012 -Ptb_hydra_engine_cpu.CACHED=1 -Ptb_hydra_engine_cpu.SRAM=1 -Ptb_hydra_engine_cpu.MEM_BYTES=$(MEM) -Ptb_hydra_engine_cpu.CACHE_SETS=$(CSETS) \
	  -o $(SIMTMP)/hydra_cpu_rts $(SIXFOLD_CACHED_RTL) sys/tb/timescale_1ns.v $(SRAM_V) sys/rtl/hydra_cpu_sram.sv \
	  sys/rtl/hydra_engine_cpu.sv sys/tb/tb_hydra_engine_cpu.sv 2>&1 | { grep -v -e 'sorry: constant selects' -e 'unique0 qualities' || true; }
	@n=0; while read -r p; do for b in rt rtc rts; do \
	  $(SIM) --tail 1 --show '^PASS' -- vvp -n $(SIMTMP)/hydra_cpu_$$b +dir=$(SIMTMP)/cpuvec_rt/$$p > $(SIMTMP)/rt_one.log 2>&1 || { cat $(SIMTMP)/rt_one.log; echo "FAIL cpu-riscv-tests: $$p on build $$b"; exit 1; }; \
	  n=$$((n+1)); done; done < $(SIMTMP)/cpuvec_rt/programs.txt; \
	  echo "PASS cpu-riscv-tests: $$(wc -l < $(SIMTMP)/cpuvec_rt/programs.txt) official riscv-tests, each passing in Sixfold's model (TOHOST 1), give the model's registers, TOHOST and cycle count on the flat, cached and SkyWater 130 SRAM builds ($$n runs)"

cpu-sram:                     ## the CPU on SkyWater 130 SRAM macros (MEM=65536 or 16384): every program vs the cached model
	@test -f $(SIXFOLD)/src/Riscv64.sv || { echo "FAIL cpu-sram: $(SIXFOLD) missing"; exit 1; }
	@test -n "$(SRAM_V)" || { echo "FAIL cpu-sram: the sky130 SRAM macro model is not under PDK_ROOT=$(PDK_ROOT)"; exit 1; }
	rm -rf $(SIMTMP)/cpuvec_s && node tools/cpu_vectors.mjs $(SIXFOLD) $(SIMTMP)/cpuvec_s > /dev/null
	iverilog -g2012 -Ptb_hydra_engine_cpu.CACHED=1 -Ptb_hydra_engine_cpu.SRAM=1 -Ptb_hydra_engine_cpu.MEM_BYTES=$(MEM) -Ptb_hydra_engine_cpu.CACHE_SETS=$(CSETS) \
	  -o $(SIMTMP)/hydra_cpu_s $(SIXFOLD_CACHED_RTL) sys/tb/timescale_1ns.v $(SRAM_V) sys/rtl/hydra_cpu_sram.sv \
	  sys/rtl/hydra_engine_cpu.sv sys/tb/tb_hydra_engine_cpu.sv 2>&1 | { grep -v -e 'sorry: constant selects' || true; }
	$(SIM) --tail 2 -- vvp -n $(SIMTMP)/hydra_cpu_s +dir=$(SIMTMP)/cpuvec_s/05_fibonacci +neg
	@n=0; while read -r p; do \
	  RUNSIM_TIMEOUT=7200 $(SIM) --tail 1 --show '^PASS' -- vvp -n $(SIMTMP)/hydra_cpu_s +dir=$(SIMTMP)/cpuvec_s/$$p || exit 1; \
	  n=$$((n+1)); done < $(SIMTMP)/cpuvec_s/programs.txt; \
	  echo "PASS cpu-sram: $$n Sixfold programs on $$(($(MEM)/2048)) SkyWater 130 SRAM macros ($(MEM) bytes) and $(CSETS)-set caches give Sixfold's model's registers, TOHOST and cycle count"

# Bare-metal C on the CPU slot, the flow of UC Berkeley EE290C's Baremetal-IDE
# lab mapped onto this chip: a platform header (sw/baremetal/hydra_cpu.h, the
# lab's chip_config.h), a linker script, crt0, and a C program built with the
# RISC-V GCC. The image runs in Sixfold's model (its console must match
# hello.expect, checked independently in Python) and then on three RTL builds,
# each compared register for register and cycle for cycle with the model:
# the flat memory, Sixfold's caches, and the chip's 8 SRAM macros (16 KiB)
# with 1 KiB caches (the latter needs the SRAM model: make sram-model).
RV_GCC ?= riscv64-unknown-elf-gcc
RV_CFLAGS = -march=rv64im_zba_zbb_zbs_zicsr -mabi=lp64 -mcmodel=medlow -O2 -ffreestanding -fno-builtin \
            -nostdlib -nostartfiles -Wall -Wextra -Werror
BM := build/baremetal
baremetal:                    ## bare-metal C (crt0, linker script, hello.c) on the CPU slot: model, then flat, cached and chip-SRAM RTL
	@command -v $(RV_GCC) > /dev/null || { echo "FAIL baremetal: $(RV_GCC) not found (apt install gcc-riscv64-unknown-elf)"; exit 1; }
	@test -n "$(SRAM_V)" || { echo "FAIL baremetal: the sky130 SRAM macro model is missing (make sram-model)"; exit 1; }
	@mkdir -p $(BM)
	$(RV_GCC) $(RV_CFLAGS) -T sw/baremetal/link.ld -o $(BM)/hello.elf sw/baremetal/crt0.S sw/baremetal/hello.c -lgcc
	riscv64-unknown-elf-objcopy -O binary $(BM)/hello.elf $(BM)/hello.bin
	@python3 -c "import zlib; a,b=0,1; exec('for _ in range(60): a,b=b,a+b'); \
	  c=zlib.crc32(b'Hello from the HYDRA-130 CPU slot\n'); \
	  want='Hello from the HYDRA-130 CPU slot\nfib(60) = 0x%016x\ncrc32   = 0x%016x\ndiv ok  = 0x%016x\n' % (a, c, 1); \
	  assert open('sw/baremetal/hello.expect').read() == want, 'hello.expect is not what Python computes'"
	rm -rf $(SIMTMP)/baremetal && node tools/baremetal_vectors.mjs $(SIXFOLD) $(BM)/hello.bin 2000 $(SIMTMP)/baremetal/hello sw/baremetal/hello.expect
	iverilog -g2012 -o $(SIMTMP)/hydra_cpu_bm $(SIXFOLD_RTL) sys/rtl/hydra_engine_cpu.sv sys/tb/tb_hydra_engine_cpu.sv 2>&1 | \
	  { grep -v -e 'sorry: constant selects' || true; }
	iverilog -g2012 -Ptb_hydra_engine_cpu.CACHED=1 -o $(SIMTMP)/hydra_cpu_bm_c $(SIXFOLD_CACHED_RTL) \
	  sys/rtl/hydra_engine_cpu.sv sys/tb/tb_hydra_engine_cpu.sv 2>&1 | { grep -v -e 'sorry: constant selects' || true; }
	iverilog -g2012 -Ptb_hydra_engine_cpu.CACHED=1 -Ptb_hydra_engine_cpu.SRAM=1 -Ptb_hydra_engine_cpu.MEM_BYTES=16384 -Ptb_hydra_engine_cpu.CACHE_SETS=16 \
	  -o $(SIMTMP)/hydra_cpu_bm_s $(SIXFOLD_CACHED_RTL) sys/tb/timescale_1ns.v $(SRAM_V) sys/rtl/hydra_cpu_sram.sv \
	  sys/rtl/hydra_engine_cpu.sv sys/tb/tb_hydra_engine_cpu.sv 2>&1 | { grep -v -e 'sorry: constant selects' || true; }
	$(SIM) --tail 1 --show '^PASS' -- vvp -n $(SIMTMP)/hydra_cpu_bm +dir=$(SIMTMP)/baremetal/hello
	$(SIM) --tail 1 --show '^PASS' -- vvp -n $(SIMTMP)/hydra_cpu_bm_c +dir=$(SIMTMP)/baremetal/hello
	$(SIM) --tail 1 --show '^PASS' -- vvp -n $(SIMTMP)/hydra_cpu_bm_s +dir=$(SIMTMP)/baremetal/hello
	@# the whole chip: loaded over I2C, secure-booted, scheduled over SPI; its printout on pad 29
	@# (the CPU's UART, given the pad by I2C OWNER) and its LEDs on pads 30-43
	$(MAKE) -s sky130-mcu      # also writes $(SIMTMP)/hydra_of_mcu.v from the current RTL
	@# boot (and load over I2C) only the words up to the image's end, whole 64-byte SHA-256 blocks
	N=$$(( ( (0x2000 + $$(stat -c %s $(BM)/hello.bin) + 63) / 64 ) * 16 )) && \
	G=$$(python3 sys/tb/boot_digest.py $(SIMTMP)/baremetal/hello/prog.hex $$N) && test -n "$$G" && \
	iverilog -g2012 -Ptb_openframe_mcu.GOLDEN=256\'h$$G -Ptb_openframe_mcu.BOOT_WORDS=$$N -I $(PIXELSTORM)/rtl -o $(SIMTMP)/hydra_of_mcu_bm \
	  $(SIMTMP)/hydra_of_mcu.v sky130/tb/tb_openframe_mcu.sv $(PIXELSTORM)/rtl/ps_*.v $(SIXFOLD_CACHED_RTL) \
	  sys/tb/timescale_1ns.v $(SRAM_V) 2>&1 | { grep -v -e 'sorry: constant selects' -e 'verinum' || true; }
	@# loading 2,256 words over a simulated I2C bus takes about half an hour (1,665 s, 2026-11-09)
	RUNSIM_TIMEOUT=3600 $(SIM) --show '^(PASS|FAIL|[0-9] )' -- vvp -n $(SIMTMP)/hydra_of_mcu_bm +dir=$(SIMTMP)/baremetal/hello
	@echo "PASS baremetal: hello.c (GCC, crt0, linker script) prints and returns what Python computes, in Sixfold's model and on the flat, cached and chip-SRAM CPU builds; on the whole chip its printout arrives on the UART pad and its LEDs on the GPIO pads"

# (make cpu, cpu-cached and cpu-sram check the UART pin and the LEDs on all 24
# of Sixfold's programs too; this is the quick subset, for verify and the mutations.
# 22_multitasking, 81,709 cycles, is left to them.)
cpu-uart:                     ## the CPU's console UART and LEDs: the printing programs' output arrives on the pin as the model printed it
	@test -f $(SIXFOLD)/src/Riscv64.sv || { echo "FAIL cpu-uart: $(SIXFOLD) missing"; exit 1; }
	node tools/cpu_vectors.mjs $(SIXFOLD) $(SIMTMP)/cpuvec_u sys/tb/programs > /dev/null
	iverilog -g2012 -o $(SIMTMP)/hydra_cpu_u $(SIXFOLD_RTL) sys/rtl/hydra_engine_cpu.sv sys/tb/tb_hydra_engine_cpu.sv 2>&1 | \
	  { grep -v -e 'sorry: constant selects' || true; }
	@n=0; c=0; for p in 01_hello 10_print_numbers 15_system_calls 20_leds_and_buttons hydra_leds_uart; do \
	  $(SIM) --tail 1 --show '^PASS' -- vvp -n $(SIMTMP)/hydra_cpu_u +dir=$(SIMTMP)/cpuvec_u/$$p || exit 1; \
	  n=$$((n+1)); c=$$((c+$$(wc -c < $(SIMTMP)/cpuvec_u/$$p/console.txt))); done; \
	  echo "PASS cpu-uart: $$n printing programs, $$c bytes, decoded from the UART pin equal to Sixfold's model's console"

cpu-rx:                       ## the CPU's console receiver and its interrupt: polled and interrupt-driven echo vs sys/tb/uart_rx_model.py
	@test -f $(SIXFOLD)/src/Riscv64.sv || { echo "FAIL cpu-rx: $(SIXFOLD) missing"; exit 1; }
	rm -rf $(SIMTMP)/cpurx && node tools/cpu_rx_prog.mjs $(SIXFOLD) $(SIMTMP)/cpurx > /dev/null
	python3 sys/tb/uart_rx_model.py $(SIMTMP)/cpurx
	iverilog -g2012 -o $(SIMTMP)/hydra_cpu_rx $(SIXFOLD_RTL) sys/rtl/hydra_engine_cpu.sv sys/tb/tb_hydra_engine_cpu_rx.sv 2>&1 | 	  { grep -v -e 'sorry: constant selects' || true; }
	iverilog -g2012 -Ptb_hydra_engine_cpu_rx.CACHED=1 -o $(SIMTMP)/hydra_cpu_rx_c $(SIXFOLD_CACHED_RTL) sys/rtl/hydra_engine_cpu.sv 	  sys/tb/tb_hydra_engine_cpu_rx.sv 2>&1 | { grep -v -e 'sorry: constant selects' -e 'sorry: Case unique' || true; }
	$(SIM) --show '^(PASS|FAIL|  )' -- vvp -n $(SIMTMP)/hydra_cpu_rx +dir=$(SIMTMP)/cpurx
	$(SIM) --show '^(PASS|FAIL|  )' -- vvp -n $(SIMTMP)/hydra_cpu_rx_c +dir=$(SIMTMP)/cpurx

cpu-spi:                      ## the CPU's SPI controller: 16 bytes each way with a mode 0 target, vs sys/tb/spi_model.py
	@test -f $(SIXFOLD)/src/Riscv64.sv || { echo "FAIL cpu-spi: $(SIXFOLD) missing"; exit 1; }
	rm -rf $(SIMTMP)/cpuspi && node tools/cpu_spi_prog.mjs $(SIXFOLD) $(SIMTMP)/cpuspi > /dev/null
	python3 sys/tb/spi_model.py $(SIMTMP)/cpuspi
	iverilog -g2012 -o $(SIMTMP)/hydra_cpu_spi $(SIXFOLD_RTL) sys/rtl/hydra_engine_cpu.sv sys/tb/tb_hydra_engine_cpu_spi.sv 2>&1 | \
	  { grep -v -e 'sorry: constant selects' || true; }
	iverilog -g2012 -Ptb_hydra_engine_cpu_spi.CACHED=1 -o $(SIMTMP)/hydra_cpu_spi_c $(SIXFOLD_CACHED_RTL) sys/rtl/hydra_engine_cpu.sv \
	  sys/tb/tb_hydra_engine_cpu_spi.sv 2>&1 | { grep -v -e 'sorry: constant selects' -e 'sorry: Case unique' || true; }
	$(SIM) --show '^(PASS|FAIL)' -- vvp -n $(SIMTMP)/hydra_cpu_spi +dir=$(SIMTMP)/cpuspi
	$(SIM) --show '^(PASS|FAIL)' -- vvp -n $(SIMTMP)/hydra_cpu_spi_c +dir=$(SIMTMP)/cpuspi

cpu-pwm:                      ## the CPU's two PWM channels: duties changed while running, cut into runs, vs sys/tb/pwm_model.py
	@test -f $(SIXFOLD)/src/Riscv64.sv || { echo "FAIL cpu-pwm: $(SIXFOLD) missing"; exit 1; }
	rm -rf $(SIMTMP)/cpupwm && mkdir -p $(SIMTMP)/cpupwm
	node tools/cpu_pwm_prog.mjs $(SIXFOLD) $(SIMTMP)/cpupwm $$(python3 sys/tb/pwm_model.py $(SIMTMP)/cpupwm) > /dev/null
	iverilog -g2012 -o $(SIMTMP)/hydra_cpu_pwm $(SIXFOLD_RTL) sys/rtl/hydra_engine_cpu.sv sys/tb/tb_hydra_engine_cpu_pwm.sv 2>&1 | \
	  { grep -v -e 'sorry: constant selects' || true; }
	iverilog -g2012 -Ptb_hydra_engine_cpu_pwm.CACHED=1 -o $(SIMTMP)/hydra_cpu_pwm_c $(SIXFOLD_CACHED_RTL) sys/rtl/hydra_engine_cpu.sv \
	  sys/tb/tb_hydra_engine_cpu_pwm.sv 2>&1 | { grep -v -e 'sorry: constant selects' -e 'sorry: Case unique' || true; }
	$(SIM) --show '^(PASS|FAIL|  )' -- vvp -n $(SIMTMP)/hydra_cpu_pwm +dir=$(SIMTMP)/cpupwm
	$(SIM) --show '^(PASS|FAIL|  )' -- vvp -n $(SIMTMP)/hydra_cpu_pwm_c +dir=$(SIMTMP)/cpupwm

cpu-netlist:                  ## the cached CPU after yosys infers its memories (caches, block memory): every program vs the cached model
	@mkdir -p build/cpu_synth $(SIMTMP)/cpu_netlist
	@test -d $(SIMTMP)/cpuvec_c || node tools/cpu_vectors.mjs $(SIXFOLD) $(SIMTMP)/cpuvec_c > /dev/null
	sv2v $(SIXFOLD_CACHED_RTL) sys/rtl/hydra_engine_cpu.sv > build/cpu_synth/cpu.v
	yosys -q -p "read_verilog build/cpu_synth/cpu.v; chparam -set CACHED 1 -set UART_DIV 4 -set UART_FIFO 128 hydra_engine_cpu; hierarchy -top hydra_engine_cpu; \
	  proc; flatten; opt -fast; memory -nomap; opt -fast; write_verilog -noattr build/cpu_synth/cpu_mem.v"
	@# the netlist has its parameters fixed (CACHED 1, MEM_BYTES 65536, CACHE_SETS 64): drop the parameter list
	sed -E 's/hydra_engine_cpu #\(.*\) dut \(/hydra_engine_cpu dut (/' sys/tb/tb_hydra_engine_cpu.sv > $(SIMTMP)/cpu_netlist/tb.sv
	@grep -q 'hydra_engine_cpu dut (' $(SIMTMP)/cpu_netlist/tb.sv || { echo 'FAIL cpu-netlist: testbench instance not rewritten'; exit 1; }
	verilator --binary --timing -Wno-fatal -Wno-lint -Wno-style -Wno-MULTIDRIVEN -GCACHED=1 --top-module tb_hydra_engine_cpu \
	  build/cpu_synth/cpu_mem.v $(SIMTMP)/cpu_netlist/tb.sv -Mdir $(SIMTMP)/cpu_netlist/obj -o vtb -j 8 > $(SIMTMP)/cpu_netlist/build.log 2>&1
	@n=0; while read -r p; do \
	  $(SIM) --tail 1 --show '^PASS' -- $(SIMTMP)/cpu_netlist/obj/vtb +dir=$(SIMTMP)/cpuvec_c/$$p || exit 1; \
	  n=$$((n+1)); done < $(SIMTMP)/cpuvec_c/programs.txt; \
	  echo "PASS cpu-netlist: $$n programs on the netlist with both caches' memories inferred by yosys give the cached model's results"

cpu-synth:                    ## synthesize the cached CPU build for ECP5 (yosys); prints the resource count
	@mkdir -p build/cpu_synth
	sv2v $(SIXFOLD_CACHED_RTL) sys/rtl/hydra_engine_cpu.sv > build/cpu_synth/cpu.v
	yosys -q -l build/cpu_synth/yosys.log -p "read_verilog build/cpu_synth/cpu.v; chparam -set CACHED 1 hydra_engine_cpu; \
	  synth_ecp5 -top hydra_engine_cpu; tee -q -o build/cpu_synth/stat.txt stat"
	@grep -E 'LUT4|TRELLIS_FF|DP16KD|TRELLIS_DPR16X4' build/cpu_synth/stat.txt && echo "PASS cpu-synth: the cached CPU maps to ECP5 cells"

cpu:                          ## the Sixfold CPU in its HYDRA wrapper: every program vs Sixfold's own model, cycle for cycle
	@test -f $(SIXFOLD)/src/Riscv64.sv || { echo "FAIL cpu: $(SIXFOLD) missing -- git submodule update --init"; exit 1; }
	rm -rf $(SIMTMP)/cpuvec && node tools/cpu_vectors.mjs $(SIXFOLD) $(SIMTMP)/cpuvec > $(SIMTMP)/cpuvec.log
	iverilog -g2012 -o $(SIMTMP)/hydra_cpu $(SIXFOLD_RTL) sys/rtl/hydra_engine_cpu.sv sys/tb/tb_hydra_engine_cpu.sv 2>&1 | \
	  { grep -v -e 'sorry: constant selects' || true; }
	$(SIM) --tail 2 -- vvp -n $(SIMTMP)/hydra_cpu +dir=$(SIMTMP)/cpuvec/05_fibonacci +neg
	@n=0; while read -r p; do \
	  RUNSIM_TIMEOUT=7200 $(SIM) --tail 1 --show '^PASS' -- vvp -n $(SIMTMP)/hydra_cpu +dir=$(SIMTMP)/cpuvec/$$p || exit 1; \
	  n=$$((n+1)); done < $(SIMTMP)/cpuvec/programs.txt; \
	  echo "PASS cpu: $$n Sixfold programs give the model's registers, TOHOST and cycle count; refusals, limit and ownership checked"

systile-cpu:                  ## CPU, GPU and TPU slots on one chip: a real Sixfold program scheduled to the CPU through ABI v2
	@test -f $(SIXFOLD)/src/Riscv64.sv || { echo "FAIL systile-cpu: $(SIXFOLD) missing"; exit 1; }
	@test -f $(PIXELSTORM)/rtl/ps_gpu_top.v || { echo "FAIL systile-cpu: $(PIXELSTORM) missing"; exit 1; }
	rm -rf $(SIMTMP)/cpuvec_sys && node tools/cpu_vectors.mjs $(SIXFOLD) $(SIMTMP)/cpuvec_sys > /dev/null
	sv2v mom/rtl/*.sv common/rtl/mom_xbar.sv engines/tpu/rtl/*.sv mem/rtl/*.sv \
	  sys/rtl/hydra_engine_tpu_dma.sv sys/rtl/hydra_engine_gpu.sv sys/rtl/hydra_engine_cpu.sv \
	  sys/rtl/hydra_abi_v2.sv sys/rtl/hydra_sys_tile.sv sys/tb/tb_sys_tile_cpu.sv > $(SIMTMP)/hydra_systile_cpu.v
	iverilog -g2012 -I $(PIXELSTORM)/rtl -o $(SIMTMP)/hydra_systile_cpu $(SIMTMP)/hydra_systile_cpu.v \
	  $(PIXELSTORM)/rtl/ps_*.v $(SIXFOLD_CACHED_RTL) 2>&1 | { grep -v -e 'sorry: constant selects' -e 'verinum' || true; }
	$(SIM) --show '^(PASS|FAIL|[0-9] )' -- vvp -n $(SIMTMP)/hydra_systile_cpu +dir=$(SIMTMP)/cpuvec_sys/05_fibonacci
	iverilog -g2012 -Ptb_sys_tile_cpu.CACHED=0 -I $(PIXELSTORM)/rtl -o $(SIMTMP)/hydra_systile_cpu_flat $(SIMTMP)/hydra_systile_cpu.v \
	  $(PIXELSTORM)/rtl/ps_*.v $(SIXFOLD_CACHED_RTL) 2>&1 | { grep -v -e 'sorry: constant selects' -e 'verinum' || true; }
	$(SIM) --show '^(PASS|FAIL|[0-9] )' -- vvp -n $(SIMTMP)/hydra_systile_cpu_flat +dir=$(SIMTMP)/cpuvec_sys/05_fibonacci

systile-boot:                 ## secure boot on the six-slot chip: the CPU runs only the image whose SHA-256 is in the mask
	@test -f $(SIXFOLD)/src/Riscv64.sv || { echo "FAIL systile-boot: $(SIXFOLD) missing"; exit 1; }
	@test -f $(PIXELSTORM)/rtl/ps_gpu_top.v || { echo "FAIL systile-boot: $(PIXELSTORM) missing"; exit 1; }
	rm -rf $(SIMTMP)/cpuvec_boot && node tools/cpu_vectors.mjs $(SIXFOLD) $(SIMTMP)/cpuvec_boot > /dev/null
	sv2v mom/rtl/*.sv common/rtl/mom_xbar.sv engines/tpu/rtl/*.sv mem/rtl/*.sv \
	  sec/rtl/hydra_sha256.sv sec/rtl/hydra_sha256_stream.sv sec/rtl/hydra_measure.sv sec/rtl/hydra_secure_boot.sv \
	  sys/rtl/hydra_engine_tpu_dma.sv sys/rtl/hydra_engine_gpu.sv sys/rtl/hydra_engine_cpu.sv \
	  sys/rtl/hydra_abi_v2.sv sys/rtl/hydra_sys_tile.sv sys/tb/tb_sys_tile_boot.sv > $(SIMTMP)/hydra_systile_boot.v
	G=$$(python3 sys/tb/boot_digest.py $(SIMTMP)/cpuvec_boot/05_fibonacci/prog.hex) && test -n "$$G" && \
	iverilog -g2012 -Ptb_sys_tile_boot.GOLDEN=256\'h$$G -I $(PIXELSTORM)/rtl -o $(SIMTMP)/hydra_systile_boot \
	  $(SIMTMP)/hydra_systile_boot.v $(PIXELSTORM)/rtl/ps_*.v $(SIXFOLD_CACHED_RTL) 2>&1 | { grep -v -e 'sorry: constant selects' -e 'verinum' || true; }
	$(SIM) --show '^(PASS|FAIL|[0-9] )' -- vvp -n $(SIMTMP)/hydra_systile_boot +dir=$(SIMTMP)/cpuvec_boot/05_fibonacci

sky130-mcu:                   ## the microcontroller build of the chip through its pads: I2C load, secure boot, SPI job on the CPU
	@test -f $(SIXFOLD)/src/Riscv64.sv || { echo "FAIL sky130-mcu: $(SIXFOLD) missing"; exit 1; }
	@test -n "$(SRAM_V)" || { echo "FAIL sky130-mcu: the sky130 SRAM macro model is not under PDK_ROOT=$(PDK_ROOT)"; exit 1; }
	rm -rf $(SIMTMP)/cpuvec_mcu && node tools/cpu_vectors.mjs $(SIXFOLD) $(SIMTMP)/cpuvec_mcu sys/tb/programs > /dev/null
	sv2v -DSYNTHESIS_OFF mom/rtl/*.sv mom/hydra_mom_pins.sv common/rtl/hydra_rst_sync.sv common/rtl/hydra_padmux.sv \
	  common/rtl/hydra_i2c_gpio.sv common/rtl/mom_xbar.sv engines/tpu/rtl/*.sv engines/simd/rtl/*.sv mem/rtl/*.sv \
	  sec/rtl/hydra_sha256.sv sec/rtl/hydra_sha256_stream.sv sec/rtl/hydra_measure.sv sec/rtl/hydra_secure_boot.sv \
	  sys/rtl/hydra_engine_tpu.sv sys/rtl/hydra_engine_simd.sv sys/rtl/hydra_engine_tpu_dma.sv sys/rtl/hydra_engine_gpu.sv \
	  sys/rtl/hydra_cpu_sram.sv sys/rtl/hydra_engine_cpu.sv \
	  sys/rtl/hydra_abi_v2.sv sys/rtl/hydra_sys_tile.sv sky130/rtl/hydra_openframe_top.sv > $(SIMTMP)/hydra_of_mcu.v
	G=$$(python3 sys/tb/boot_digest.py $(SIMTMP)/cpuvec_mcu/hydra_leds_uart/prog.hex 2112) && test -n "$$G" && \
	iverilog -g2012 -Ptb_openframe_mcu.GOLDEN=256\'h$$G -I $(PIXELSTORM)/rtl -o $(SIMTMP)/hydra_of_mcu \
	  $(SIMTMP)/hydra_of_mcu.v sky130/tb/tb_openframe_mcu.sv $(PIXELSTORM)/rtl/ps_*.v $(SIXFOLD_CACHED_RTL) \
	  sys/tb/timescale_1ns.v $(SRAM_V) 2>&1 | { grep -v -e 'sorry: constant selects' -e 'verinum' || true; }
	@# about 270 s on an idle machine; it passed 900 s on a loaded one (2026-11-09)
	RUNSIM_TIMEOUT=2400 $(SIM) --show '^(PASS|FAIL|[0-9] )' -- vvp -n $(SIMTMP)/hydra_of_mcu +dir=$(SIMTMP)/cpuvec_mcu/hydra_leds_uart

systile-disp:                 ## the CPU hands work to the scheduler through its dispatch port
	@test -f $(SIXFOLD)/src/Riscv64.sv || { echo "FAIL systile-disp: $(SIXFOLD) missing"; exit 1; }
	@test -f $(PIXELSTORM)/rtl/ps_gpu_top.v || { echo "FAIL systile-disp: $(PIXELSTORM) missing"; exit 1; }
	node tools/cpu_disp_prog.mjs $(SIXFOLD) $(SIMTMP)/cpudisp > /dev/null
	sv2v mom/rtl/*.sv common/rtl/mom_xbar.sv engines/tpu/rtl/*.sv mem/rtl/*.sv \
	  sys/rtl/hydra_engine_tpu_dma.sv sys/rtl/hydra_engine_gpu.sv sys/rtl/hydra_engine_cpu.sv \
	  sys/rtl/hydra_abi_v2.sv sys/rtl/hydra_sys_tile.sv sys/tb/tb_sys_tile_disp.sv > $(SIMTMP)/hydra_systile_disp.v
	iverilog -g2012 -I $(PIXELSTORM)/rtl -o $(SIMTMP)/hydra_systile_disp $(SIMTMP)/hydra_systile_disp.v \
	  $(PIXELSTORM)/rtl/ps_*.v $(SIXFOLD_CACHED_RTL) 2>&1 | { grep -v -e 'sorry: constant selects' -e 'verinum' || true; }
	$(SIM) --show '^(PASS|FAIL|[0-9] )' -- vvp -n $(SIMTMP)/hydra_systile_disp +dir=$(SIMTMP)/cpudisp

harness:                      ## the PC protocol, end to end
	cd fpga && sv2v ../mom/rtl/*.sv ../mom/hydra_mom_pins.sv ../common/rtl/hydra_rst_sync.sv \
	  rtl/hydra_fpga_uart_rx.sv rtl/hydra_fpga_uart_tx.sv rtl/hydra_fpga_bridge.sv \
	  rtl/hydra_fpga_tt_harness.sv > $(SIMTMP)/hydra_harness.v && \
	  iverilog -g2012 -o $(SIMTMP)/hydra_harness $(SIMTMP)/hydra_harness.v tb_fpga_harness.sv && \
	  $(SIM) --tail 2 -- vvp -n $(SIMTMP)/hydra_harness

jtag-harness:                 ## two host paths (UART and JTAG) into one tile, each alone and together
	cd fpga && sv2v ../mom/rtl/*.sv ../mom/hydra_mom_pins.sv ../common/rtl/hydra_rst_sync.sv \
	  ../dbg/rtl/hydra_jtag_tap.sv ../dbg/rtl/hydra_jtag_bridge.sv \
	  rtl/hydra_fpga_uart_rx.sv rtl/hydra_fpga_uart_tx.sv rtl/hydra_fpga_bridge.sv rtl/hydra_fpga_jtag_host.sv \
	  rtl/hydra_fpga_tt_jtag_harness.sv > $(SIMTMP)/hydra_jharness.v && \
	  iverilog -g2012 -o $(SIMTMP)/hydra_jharness $(SIMTMP)/hydra_jharness.v tb_fpga_jtag_harness.sv && \
	  $(SIM) --tail 4 -- vvp -n $(SIMTMP)/hydra_jharness

PIXELSTORM := ext/pixelstorm-gpu
gpu:                          ## the Pixelstorm GPU over a HYDRA bank: real kernels vs Pixelstorm's own model
	@test -f $(PIXELSTORM)/rtl/ps_gpu_top.v || { echo "FAIL gpu: $(PIXELSTORM) missing -- git submodule update --init"; exit 1; }
	rm -rf $(SIMTMP)/gpuvec
	node tools/gpu_vectors.js $(PIXELSTORM) $(SIMTMP)/gpuvec 4096 sys/tb/gpu_kernels
	sv2v sys/rtl/hydra_engine_gpu.sv mem/rtl/hydra_spram.sv > $(SIMTMP)/hydra_gpu.v
	iverilog -g2012 -I $(PIXELSTORM)/rtl -o $(SIMTMP)/hydra_gpu $(SIMTMP)/hydra_gpu.v \
	  $(PIXELSTORM)/rtl/ps_*.v sys/tb/tb_hydra_engine_gpu.sv
	$(SIM) --tail 2 -- vvp -n $(SIMTMP)/hydra_gpu +dir=$(SIMTMP)/gpuvec/01_vector_add +neg
	@n=0; while read -r k; do \
	  $(SIM) --tail 1 --show '^PASS' -- vvp -n $(SIMTMP)/hydra_gpu +dir=$(SIMTMP)/gpuvec/$$k || exit 1; \
	  n=$$((n+1)); done < $(SIMTMP)/gpuvec/kernels.txt; \
	  echo "PASS gpu: $$n kernels match Pixelstorm's model over a HYDRA bank; refusals, ownership and range checked"

xbar:                         ## the engine crossbar against its model and proofs
	cd common/tb && python3 xbar_model.py xbar_vectors.hex 20000 179 && \
	  iverilog -g2012 -o $(SIMTMP)/hydra_xbar ../rtl/mom_xbar.sv tb_mom_xbar.sv && \
	  $(SIM) --tail 1 -- vvp -n $(SIMTMP)/hydra_xbar
	cd common/formal && sby -f mom_xbar.sby prove | tail -1

xbar-bound:                   ## the crossbar at NENG = 1, 5, 7 and 8 (RTL-08)
	iverilog -g2012 -o $(SIMTMP)/hydra_xbar_bound common/rtl/mom_xbar.sv common/tb/tb_mom_xbar_bound.sv
	$(SIM) --show '^(PASS|FAIL)' -- vvp -n $(SIMTMP)/hydra_xbar_bound

system:                       ## the dispatcher, the crossbar and five engines
	sv2v mom/rtl/mom_pkg.sv mom/rtl/mom_features.sv \
	  mom/rtl/mom_param_rom.sv mom/rtl/mom_cost_engine.sv \
	  mom/rtl/mom_calibrate.sv mom/rtl/mom_select.sv \
	  mom/rtl/mom_scoreboard.sv mom/rtl/mom_top.sv \
	  common/rtl/mom_xbar.sv tt/tb/tb_mom_system.sv > $(SIMTMP)/hydra_sys.v
	iverilog -g2012 -o $(SIMTMP)/hydra_sys $(SIMTMP)/hydra_sys.v
	$(SIM) --tail 4 -- vvp -n $(SIMTMP)/hydra_sys

tpu:                          ## TPU: golden-model comparison and the port proof
	python3 engines/tpu/tb/tpu_model.py 4
	sv2v engines/tpu/rtl/*.sv engines/tpu/tb/tb_tpu.sv > $(SIMTMP)/hydra_tpu.v
	iverilog -g2012 -o $(SIMTMP)/hydra_tpu $(SIMTMP)/hydra_tpu.v
	$(SIM) --tail 2 -- vvp -n $(SIMTMP)/hydra_tpu
	cd engines/tpu && sv2v --define=FORMAL -E Assert rtl/tpu_pkg.sv rtl/tpu_ctrl.sv \
	  > formal/tpu_ctrl_sv2v.v && cd formal && sby -f tpu_ctrl.sby prove | tail -1

tpu-mutate:                   ## break the TPU nine ways; each must be caught
	python3 engines/tpu/formal/mutate_tpu.py

systile:                      ## dispatcher + crossbar + engines over SPI
	sv2v mom/rtl/*.sv common/rtl/mom_xbar.sv \
	  sys/rtl/hydra_sys_tile.sv sys/tb/tb_sys_tile.sv > $(SIMTMP)/hydra_systile.v
	iverilog -g2012 -o $(SIMTMP)/hydra_systile $(SIMTMP)/hydra_systile.v
	$(SIM) --tail 5 -- vvp -n $(SIMTMP)/hydra_systile

simd:                         ## vector unit: model comparison and port proof
	python3 engines/simd/tb/simd_model.py 4
	sv2v engines/simd/rtl/*.sv engines/simd/tb/tb_simd.sv > $(SIMTMP)/hydra_simd.v
	iverilog -g2012 -o $(SIMTMP)/hydra_simd $(SIMTMP)/hydra_simd.v
	$(SIM) --tail 2 -- vvp -n $(SIMTMP)/hydra_simd
	cd engines/simd && sv2v --define=FORMAL -E Assert rtl/simd_pkg.sv rtl/simd_ctrl.sv \
	  > formal/simd_ctrl_sv2v.v && cd formal && sby -f simd_ctrl.sby prove | tail -1

ntt:                          ## butterfly engine: model comparison and proof
	python3 engines/ntt/tb/ntt_model.py 4
	sv2v engines/ntt/rtl/*.sv engines/ntt/tb/tb_ntt.sv > $(SIMTMP)/hydra_ntt.v
	iverilog -g2012 -o $(SIMTMP)/hydra_ntt $(SIMTMP)/hydra_ntt.v
	$(SIM) --tail 2 -- vvp -n $(SIMTMP)/hydra_ntt
	cd engines/ntt && sv2v --define=FORMAL -E Assert rtl/ntt_pkg.sv rtl/ntt_ctrl.sv \
	  > formal/ntt_ctrl_sv2v.v && cd formal && sby -f ntt_ctrl.sby prove | tail -1

dma:                          ## the array fed from real memory, results in memory
	python3 mem/tb/dma_model.py 6
	sv2v engines/tpu/rtl/*.sv mem/rtl/*.sv sys/rtl/hydra_engine_tpu_dma.sv \
	  mem/tb/tb_hydra_dma.sv > $(SIMTMP)/hydra_dma.v
	iverilog -g2012 -o $(SIMTMP)/hydra_dma $(SIMTMP)/hydra_dma.v
	$(SIM) --tail 2 -- vvp -n $(SIMTMP)/hydra_dma
	cd mem && sv2v --define=FORMAL -E Assert rtl/hydra_dma_agen.sv rtl/hydra_dma_gemm.sv \
	  > formal/hydra_dma_sv2v.v && cd formal && sby -f hydra_dma_gemm.sby prove | tail -1

dma-simd:                     ## the vector unit fed from memory (it stalls; the array does not)
	python3 mem/tb/dma_simd_model.py 8 > /dev/null
	sv2v engines/simd/rtl/*.sv mem/rtl/*.sv sys/rtl/hydra_engine_simd_dma.sv \
	  mem/tb/tb_hydra_dma_simd.sv > $(SIMTMP)/hydra_dma_simd.v
	iverilog -g2012 -o $(SIMTMP)/hydra_dma_simd $(SIMTMP)/hydra_dma_simd.v
	$(SIM) --tail 2 -- vvp -n $(SIMTMP)/hydra_dma_simd

dma-ntt:                      ## the butterfly engine fed from three banks
	python3 mem/tb/dma_ntt_model.py > /dev/null
	sv2v engines/ntt/rtl/*.sv mem/rtl/*.sv sys/rtl/hydra_engine_ntt_dma.sv \
	  mem/tb/tb_hydra_dma_ntt.sv > $(SIMTMP)/hydra_dma_ntt.v
	iverilog -g2012 -o $(SIMTMP)/hydra_dma_ntt $(SIMTMP)/hydra_dma_ntt.v
	$(SIM) --show 'PASS|FAIL' -- vvp -n $(SIMTMP)/hydra_dma_ntt

memboard:                     ## the whole path over the serial port
	python3 mem/tb/dma_model.py 6 > /dev/null
	sv2v mom/rtl/*.sv common/rtl/mom_xbar.sv engines/tpu/rtl/*.sv \
	  engines/simd/rtl/*.sv mem/rtl/*.sv sys/rtl/hydra_engine_tpu.sv \
	  sys/rtl/hydra_engine_simd.sv sys/rtl/hydra_engine_tpu_dma.sv \
	  sys/rtl/hydra_sys_tile.sv fpga/rtl/hydra_fpga_uart_rx.sv fpga/rtl/hydra_fpga_uart_tx.sv \
	  fpga/rtl/hydra_fpga_bridge.sv fpga/rtl/hydra_fpga_mem_harness.sv \
	  fpga/tb_fpga_mem.sv > $(SIMTMP)/hydra_memboard.v
	iverilog -g2012 -o $(SIMTMP)/hydra_memboard $(SIMTMP)/hydra_memboard.v
	$(SIM) --tail 2 -- vvp -n $(SIMTMP)/hydra_memboard

dma-mutate:                   ## break the memory path 26 ways, each audit fix among them
	python3 mem/formal/mutate_dma.py

ntt-moduli:                   ## the butterfly engine at every standardised modulus, alone and through memory
	./scripts/ntt_moduli.sh

ntt-mutate:                   ## break the butterfly engine nine ways
	python3 engines/ntt/formal/mutate_ntt.py

simd-mutate:                  ## break the vector unit ten ways
	python3 engines/simd/formal/mutate_simd.py

systile-two:                  ## the dispatcher routing between TWO real engines
	python3 sys/tb/simd_pattern_model.py > /dev/null
	python3 sys/tb/tpu_pattern_model.py 4 > /dev/null
	sv2v mom/rtl/*.sv common/rtl/mom_xbar.sv engines/tpu/rtl/*.sv \
	  engines/simd/rtl/*.sv sys/rtl/hydra_engine_tpu.sv sys/rtl/hydra_engine_simd.sv \
	  sys/rtl/hydra_sys_tile.sv sys/tb/tb_sys_tile_two.sv > $(SIMTMP)/hydra_two.v
	iverilog -g2012 -o $(SIMTMP)/hydra_two $(SIMTMP)/hydra_two.v
	$(SIM) --tail 3 -- vvp -n $(SIMTMP)/hydra_two

uart-baud:                    ## every board image's serial port against an independently timed host, +-2% (audit R4)
	./scripts/uart_baud.sh

ci-selftest:                  ## break the design one stage at a time; every break must fail its target
	./scripts/ci_selftest.sh

systile-mem:                  ## the dispatcher and the memory-fed array, two jobs back to back (audit R1)
	sv2v mom/rtl/*.sv common/rtl/hydra_rst_sync.sv common/rtl/mom_xbar.sv engines/tpu/rtl/*.sv \
	  engines/simd/rtl/*.sv mem/rtl/*.sv sys/rtl/hydra_engine_tpu.sv sys/rtl/hydra_engine_simd.sv \
	  sys/rtl/hydra_engine_tpu_dma.sv sys/rtl/hydra_sys_tile.sv sys/tb/tb_sys_tile_mem.sv > $(SIMTMP)/hydra_systile_mem.v
	iverilog -g2012 -o $(SIMTMP)/hydra_systile_mem $(SIMTMP)/hydra_systile_mem.v
	$(SIM) --show '^(PASS|FAIL|job)' -- vvp -n $(SIMTMP)/hydra_systile_mem

systile-gpu:                  ## six slots: the scheduler sends INT32 GEMM to the GPU, INT8 to the array
	@test -f $(PIXELSTORM)/rtl/ps_gpu_top.v || { echo "FAIL systile-gpu: $(PIXELSTORM) missing"; exit 1; }
	rm -rf $(SIMTMP)/gpuvec_sys && node tools/gpu_vectors.js $(PIXELSTORM) $(SIMTMP)/gpuvec_sys 4096 > /dev/null
	sv2v mom/rtl/*.sv common/rtl/mom_xbar.sv engines/tpu/rtl/*.sv mem/rtl/*.sv \
	  sys/rtl/hydra_engine_tpu_dma.sv sys/rtl/hydra_engine_gpu.sv sys/rtl/hydra_sys_tile.sv \
	  sys/tb/tb_sys_tile_gpu.sv > $(SIMTMP)/hydra_systile_gpu.v
	iverilog -g2012 -I $(PIXELSTORM)/rtl -o $(SIMTMP)/hydra_systile_gpu $(SIMTMP)/hydra_systile_gpu.v $(PIXELSTORM)/rtl/ps_*.v
	$(SIM) --show '^(PASS|FAIL|GPU)' -- vvp -n $(SIMTMP)/hydra_systile_gpu +dir=$(SIMTMP)/gpuvec_sys/07_matmul

systile-abi:                  ## ABI version 2 end to end: contexts, modes, forced engines, no fallback
	@test -f $(PIXELSTORM)/rtl/ps_gpu_top.v || { echo "FAIL systile-abi: $(PIXELSTORM) missing"; exit 1; }
	rm -rf $(SIMTMP)/gpuvec_abi && node tools/gpu_vectors.js $(PIXELSTORM) $(SIMTMP)/gpuvec_abi 4096 > /dev/null
	sv2v mom/rtl/*.sv common/rtl/mom_xbar.sv engines/tpu/rtl/*.sv mem/rtl/*.sv \
	  sys/rtl/hydra_engine_tpu_dma.sv sys/rtl/hydra_engine_gpu.sv sys/rtl/hydra_abi_v2.sv \
	  sys/rtl/hydra_sys_tile.sv sys/tb/tb_sys_tile_abi.sv > $(SIMTMP)/hydra_systile_abi.v
	iverilog -g2012 -I $(PIXELSTORM)/rtl -o $(SIMTMP)/hydra_systile_abi $(SIMTMP)/hydra_systile_abi.v $(PIXELSTORM)/rtl/ps_*.v
	$(SIM) --show '^(PASS|FAIL|[0-9] )' -- vvp -n $(SIMTMP)/hydra_systile_abi +dir=$(SIMTMP)/gpuvec_abi/07_matmul

systile-tpu:                  ## the dispatcher scheduling the REAL array
	python3 sys/tb/tpu_pattern_model.py 4 > /dev/null
	sv2v mom/rtl/*.sv common/rtl/mom_xbar.sv engines/tpu/rtl/*.sv \
	  sys/rtl/hydra_engine_tpu.sv sys/rtl/hydra_sys_tile.sv \
	  sys/tb/tb_sys_tile_tpu.sv > $(SIMTMP)/hydra_systile_tpu.v
	iverilog -g2012 -o $(SIMTMP)/hydra_systile_tpu $(SIMTMP)/hydra_systile_tpu.v
	$(SIM) --tail 4 -- vvp -n $(SIMTMP)/hydra_systile_tpu

lint-fpga:                    ## Verilator -Wall on every FPGA image (plans/*.yaml), no waivers
	python3 tools/lint/lint_fpga.py

lint:                         ## Verilator -Wall: the tile netlist, the OpenFrame chip and every FPGA image, zero warnings
	SIMTMP=$(SIMTMP) ./tools/lint/lint.sh
	python3 tools/lint/lint_fpga.py

secure-boot:                  ## the CPU's secure boot: tampered image refused, real image verified, digests vs hashlib
	@mkdir -p $(SIMTMP)/sboot
	sv2v sec/rtl/hydra_sha256.sv sec/rtl/hydra_sha256_stream.sv sec/rtl/hydra_measure.sv \
	  sec/rtl/hydra_secure_boot.sv > $(SIMTMP)/hydra_sboot.v
	G=$$(python3 sec/tb/secure_boot_model.py $(SIMTMP)/sboot) && test -n "$$G" && \
	iverilog -g2012 -Ptb_secure_boot.GOLDEN=256\'h$$G -o $(SIMTMP)/hydra_sboot \
	  $(SIMTMP)/hydra_sboot.v sec/tb/tb_secure_boot.sv
	$(SIM) --tail 2 -- vvp -n $(SIMTMP)/hydra_sboot +dir=$(SIMTMP)/sboot

i2c-gpio:                     ## the chip's I2C target and 15 GPIO against an independent model
	python3 common/tb/i2c_gpio_model.py $(SIMTMP)/i2c_gpio_vectors.txt 400
	iverilog -g2012 -o $(SIMTMP)/i2c_gpio common/rtl/hydra_i2c_gpio.sv common/tb/tb_i2c_gpio.sv
	$(SIM) --tail 2 -- vvp -n $(SIMTMP)/i2c_gpio +vec=$(SIMTMP)/i2c_gpio_vectors.txt

sky130:                       ## the chip through its pads: pad mux, bring-up, SPI, I2C and GPIO
	sv2v mom/rtl/*.sv mom/hydra_mom_pins.sv common/rtl/hydra_rst_sync.sv \
	  common/rtl/hydra_padmux.sv common/rtl/hydra_i2c_gpio.sv \
	  sky130/rtl/hydra_openframe_top.sv > $(SIMTMP)/hydra_of.v
	iverilog -g2012 -o $(SIMTMP)/hydra_of $(SIMTMP)/hydra_of.v sky130/tb/tb_openframe.sv
	$(SIM) --tail 2 -- vvp -n $(SIMTMP)/hydra_of

area:                         ## sky130 cell area of the tile, v1 against v2
	./tools/sky130_area.sh HEAD b179c6b

area-ntt:                     ## sky130 cell area of the butterfly engine, each modulus (slow: desktop)
	./tools/ntt_area.sh

isa:                          ## regenerate every instruction document
	python3 tools/gen_isa_doc.py
	python3 tools/isa/gen_cpu_isa.py
	python3 tools/isa/gen_gpu_isa.py

isa-check:                    ## fail if any instruction document has drifted
	python3 tools/gen_isa_doc.py --check
	python3 tools/isa/gen_cpu_isa.py --check
	python3 tools/isa/gen_gpu_isa.py --check

capacity:                     ## which board holds what
	python3 tools/capacity.py

tools:                        ## PLL solver vs the vendor calculators, host encodings
	python3 -m pytest tools/test_pllcalc.py tools/test_hydra_host.py -q
	python3 tools/drt_progress.py --selftest
	python3 tools/harden_ladder.py --selftest

boards:                       ## board files still match their vendor sources
	python3 tools/import_boards.py check

bind:                         ## generated board files still match plan + RTL
	@for p in plans/*.yaml; do python3 tools/hydra_bind.py check --plan $$p; done

mutate:                       ## slow: every test must be able to fail
	cd common/formal && python3 mutate_targets.py
	python3 mem/formal/mutate_dma.py
	python3 tools/mutate_mom.py
	python3 tools/mutate_cost_mux.py
	cd $(TILE) && python3 test/mutate_sim.py

clean:
	rm -rf fpga/build/*/{*.v,*.json,*.config,*.asc,*.bin,*.bit} \
	       common/tb/padmux_vectors.hex $(TILE)/test/sim_build common/formal/*_prove \
	       common/formal/*_cover tt/formal/*_prove tt/formal/*_cover

check-deps:                   ## every tool and Python package make verify needs, named up front
	@./scripts/check_deps.sh

# The full chip against shuttles other than Tiny Tapeout (docs/tapeout/shuttles.md). Needs build/ext/caravel/
# (docs/tapeout/README.md); without it the OpenFrame checks report BLOCKED instead of failing.
.PHONY: shuttle-check
shuttle-check:
	python3 tools/shuttle_check.py
