#!/usr/bin/env python3
"""lint_fpga.py -- Verilator -Wall on every FPGA image (make lint-fpga, part of make lint).

For each plan in plans/*.yaml: the plan's core with its sources and the reset synchroniser
tools/hydra_bind.py adds to every board top, linted with tools/lint/waivers_fpga.vlt. Fails on any
warning or error. Before v72 the FPGA images were built by Yosys and nextpnr and never linted
(the second audit's deferred item); 226 warnings were found then and fixed.
"""
import pathlib, re, subprocess, sys
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
WAIVERS = ROOT / "tools/lint/waivers_fpga.vlt"

def main():
    bad = 0
    plans = sorted((ROOT / "plans").glob("*.yaml"))
    for p in plans:
        plan = yaml.safe_load(p.read_text())
        srcs = list(plan["sources"]) + ["common/rtl/hydra_rst_sync.sv"]
        cmd = ["verilator", "--lint-only", "-Wall", "--top-module", plan["core"], str(WAIVERS)] + [str(ROOT / s) for s in srcs]
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        msgs = [l for l in r.stderr.splitlines() if l.startswith(("%Warning", "%Error"))]
        if r.returncode != 0 or msgs:
            bad += 1
            print(f"  FAIL   {p.stem} ({plan['core']}): {len(msgs)} messages")
            for l in msgs[:20]:
                print("        ", l)
        else:
            print(f"  clean  {p.stem} ({plan['core']})")
    if bad:
        sys.exit(f"FAIL lint-fpga: {bad} of {len(plans)} FPGA images are not Verilator -Wall clean")
    print(f"PASS lint-fpga: all {len(plans)} FPGA images are Verilator -Wall clean (waivers: tools/lint/waivers_fpga.vlt)")

if __name__ == "__main__":
    main()
