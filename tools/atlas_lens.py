#!/usr/bin/env python3
"""
atlas_lens.py -- one piece of the tile seen four ways, every view read from a tool or a file.

The piece is the cost-evaluation sequencer in tt/tile/src/rtl/mom_top.sv: three registers (eval_busy, idx,
phase) that walk the one shared cost engine over the five engine rows, two cycles each. The atlas shows it as

  state machine  every state the RTL can reach and every transition, found by running the RTL's own always
                 block in Icarus Verilog for every register value and every input, then walking from reset.
                 Each transition names the RTL line whose branch fired (the harness marks each branch).
  RTL            the source lines of that block, as committed.
  gates          the hardened netlist's flip-flops for those registers and the logic that computes their next
                 value, traced back from each flip-flop's D pin (buffers inserted by the flow are walked through
                 and counted, not drawn); each gate's function is the PDK Liberty file's.
  transistors    for each cell type in that logic, its transistors from the PDK SPICE netlist (type, W, L, the
                 nets on drain, gate and source) and its layout from the PDK GDS (diffusion, poly, contacts,
                 local interconnect, metal 1).

Everything is written to docs/atlas/lens.json with the source files' sha256; the page draws from it.

  python3 tools/atlas_lens.py            extract (needs the hardened run, the PDK and iverilog)
  python3 tools/atlas_lens.py --check    lens.json is current with its sources (when present)
"""
import hashlib, json, os, pathlib, re, subprocess, sys, tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
HOME = pathlib.Path.home()
OUT = ROOT / "docs/atlas/lens.json"
RTL = ROOT / "tt/tile/src/rtl/mom_top.sv"
PKG = ROOT / "tt/tile/src/rtl/mom_pkg.sv"
FACTS = ROOT / "docs/tapeout/facts.json"
REGS = ["eval_busy", "idx", "phase"]                     # the sequencer's state, in the order a state is written
NET = {"eval_busy": r"\u_mom.eval_busy", "idx": r"\u_mom.g_shared.idx", "phase": r"\u_mom.g_shared.phase"}
INPUTS = ["f_valid", "c_valid", "c_ready"]
MAX_DEPTH = 6                                            # logic levels drawn behind each flip-flop
CLOCKING = ("CLK", "RESET_B", "SET_B")                   # every flip-flop has these; drawn once, not traced


def sha(p):
    return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()[:16]


def rel(p):
    p = pathlib.Path(p)
    for base, name in ((ROOT, ""), (HOME, "~/")):
        try:
            return name + str(p.relative_to(base))
        except ValueError:
            pass
    return str(p)


def expand(p):
    return pathlib.Path(str(p).replace("~/", str(HOME) + "/", 1))


# ------------------------------------------------------------------------------------------------ RTL
def rtl_block():
    """The sequencer's source lines: from its register declarations to the line after its always block."""
    lines = RTL.read_text().splitlines()
    a = next(i for i, l in enumerate(lines) if re.search(r"logic \[2:0\] idx;", l))
    b = next(i for i, l in enumerate(lines) if i > a and "assign eval_done" in l)
    return a + 1, lines[a:b + 1]                       # 1-based first line, the lines


def neng():
    m = re.search(r"localparam\s+int\s+unsigned\s+ENG_N\s*=\s*(\d+)", PKG.read_text())
    return int(m.group(1))


def engine_names():
    m = re.search(r"typedef\s+enum[^{]*\{([^}]*)\}\s*engine_e", PKG.read_text(), re.S)
    names = [re.sub(r"=.*", "", x).strip() for x in re.sub(r"//[^\n]*", "", m.group(1)).split(",")]
    return [n.replace("ENG_", "") for n in names if n]


def fsm():
    """Every reachable state and transition of the sequencer, by simulating its own always block."""
    first, lines = rtl_block()
    body, branches = [], {}
    for k, l in enumerate(lines):
        n = first + k
        s = l.replace("always_ff", "always")            # Icarus lets the harness set an `always` block's registers
        if re.search(r"\bbegin\s*$", s) and ("if" in s or "else" in s):
            s = s + f" br = {n};"                     # mark which branch ran, by its line number
            branches[n] = l.strip()
        body.append(s)
    nen = neng()
    tb = f"""
module seq #(parameter int NENG = {nen}) (input logic clk, rst_n, f_valid, c_valid, c_ready);
  logic eval_busy; logic eval_done; integer br;
{chr(10).join(body)}
endmodule
module tb;
  logic clk = 0, rst_n = 0, f_valid = 0, c_valid = 0, c_ready = 0; integer eb, ix, ph, in;
  seq dut(.*);
  initial begin
    #1 rst_n = 1; #1 rst_n = 0; #1 $display("R %0d %0d %0d", dut.eval_busy, dut.idx, dut.phase); rst_n = 1; #1;
    for (eb = 0; eb < 2; eb++) for (ix = 0; ix < 8; ix++) for (ph = 0; ph < 2; ph++) for (in = 0; in < 8; in++) begin
      dut.eval_busy = eb; dut.idx = ix; dut.phase = ph; {{f_valid, c_valid, c_ready}} = in; dut.br = 0;
      #1 clk = 1; #1 $display("T %0d %0d %0d %0d %0d %0d %0d %0d", eb, ix, ph, in, dut.eval_busy, dut.idx, dut.phase, dut.br);
      clk = 0; #1;
    end
    $finish;
  end
endmodule
"""
    with tempfile.TemporaryDirectory() as d:
        src = pathlib.Path(d) / "seq_tb.sv"
        src.write_text(tb)
        out = pathlib.Path(d) / "a.out"
        subprocess.run(["iverilog", "-g2012", "-o", str(out), str(src)], check=True, capture_output=True, text=True)
        run = subprocess.run(["vvp", "-n", str(out)], check=True, capture_output=True, text=True).stdout
    reset, table = None, {}
    for line in run.splitlines():
        t = line.split()
        if t and t[0] == "R":
            reset = tuple(map(int, t[1:4]))
        elif t and t[0] == "T":
            v = list(map(int, t[1:]))
            table[(v[0], v[1], v[2], v[3])] = (tuple(v[4:7]), v[7])
    # walk from reset
    seen, todo, edges = [reset], [reset], {}
    while todo:
        s = todo.pop(0)
        for i in range(8):
            nxt, br = table[(s[0], s[1], s[2], i)]
            edges.setdefault((s, nxt, br), []).append(i)
            if nxt not in seen:
                seen.append(nxt); todo.append(nxt)
    eng = engine_names()

    def name(s):
        if not s[0]:
            return "IDLE"
        return f"{eng[s[1]] if s[1] < len(eng) else s[1]} · {'capture' if s[2] else 'present'}"

    def sid(s):
        return f"s{s[0]}{s[1]}{s[2]}"
    order = sorted(seen, key=lambda s: (s[0], s[1], s[2]))
    states = [{"id": sid(s), "eval_busy": s[0], "idx": s[1], "phase": s[2], "name": name(s),
               "engine": (eng[s[1]] if s[0] and s[1] < len(eng) else None)} for s in order]

    def cond(ins):
        """The inputs that take this edge, as the combinations of (f_valid, c_valid, c_ready)."""
        if len(ins) == 8:
            return "always"
        return " or ".join(f"f_valid={i >> 2 & 1} c_valid={i >> 1 & 1} c_ready={i & 1}" for i in sorted(ins))
    E = [{"from": sid(a), "to": sid(b), "line": br or None, "branch": branches.get(br), "inputs": sorted(ins),
          "cond": cond(ins)} for (a, b, br), ins in sorted(edges.items(), key=lambda e: (e[0][0], e[0][1]))]
    return {"regs": REGS, "inputs": INPUTS, "neng": nen, "reset": sid(reset), "states": states, "edges": E,
            "explored": len(table), "how": "iverilog -g2012, every register value and input from the RTL block, walked from reset"}


# --------------------------------------------------------------------------------------------- Liberty
def liberty(path):
    """Pin directions and output functions per cell, from a Liberty file."""
    cells, cur, pin = {}, None, None
    depth, cell_depth, pin_depth = 0, None, None
    for raw in open(path):
        l = raw.strip()
        m = re.match(r'cell\s*\(\s*"?([\w]+)"?\s*\)\s*\{', l)
        if m:
            cur = m.group(1); cells[cur] = {"pins": {}, "func": {}, "ff": False}; cell_depth = depth
        m = re.match(r'pin\s*\(\s*"?([\w]+)"?\s*\)\s*\{', l)
        if m and cur:
            pin = m.group(1); pin_depth = depth
        if cur and re.match(r"ff\s*\(", l):
            cells[cur]["ff"] = True
        m = re.match(r'direction\s*:\s*"?(\w+)"?', l)
        if m and cur and pin:
            cells[cur]["pins"][pin] = m.group(1)
        m = re.match(r'function\s*:\s*"([^"]*)"', l)
        if m and cur and pin:
            cells[cur]["func"][pin] = m.group(1)
        depth += l.count("{") - l.count("}")
        if pin is not None and depth <= pin_depth:
            pin = None
        if cur is not None and depth <= cell_depth:
            cur = None
    return cells


# --------------------------------------------------------------------------------------------- netlist
def netlist(path):
    """Instances of the hardened netlist: name -> (cell type, {pin: net})."""
    t = pathlib.Path(path).read_text()
    inst = {}
    for m in re.finditer(r"^\s*(sky130_\w+)\s+(\S+)\s*\((.*?)\);", t, re.S | re.M):
        pins = {p: n.strip() for p, n in re.findall(r"\.(\w+)\(\s*([^()]*?)\s*\)", m.group(3))}
        inst[m.group(2)] = (m.group(1), pins)
    return inst


def is_buffer(cell, lib):
    """A cell whose only output is a copy of one input: the flow's buffers, hold and delay cells."""
    c = lib.get(cell)
    if not c:
        return False
    outs = [p for p, d in c["pins"].items() if d == "output"]
    return len(outs) == 1 and c["func"].get(outs[0], "").strip() in ("A", "(A)")


def gates(inst, lib):
    drv = {}
    for name, (cell, pins) in inst.items():
        c = lib.get(cell)
        if not c:
            continue
        for p, n in pins.items():
            if c["pins"].get(p) == "output":
                drv[n] = (name, p)
    # the sequencer's flip-flops: the instances whose Q is one of the named register nets
    regs = []
    for r in REGS:
        for b in ([f"{NET[r]}[{i}]" for i in range(3)] if r == "idx" else [NET[r]]):
            d = drv.get(b)
            if d:
                regs.append({"reg": r, "bit": b.replace("\\u_mom.", "").replace("g_shared.", ""), "inst": d[0],
                             "cell": inst[d[0]][0]})
    keep, edges, bounds, buffers = {}, set(), {}, 0

    def through(net):
        """Follow a net back through buffers to the logic that drives it."""
        nonlocal buffers
        hops = 0
        while net in drv and is_buffer(inst[drv[net][0]][0], lib) and hops < 20:
            name = drv[net][0]; cell, pins = inst[name]
            net = pins.get("A"); buffers += 1; hops += 1
        return net

    def visit(name, depth):
        cell, pins = inst[name]
        c = lib[cell]
        for p, n in pins.items():
            if c["pins"].get(p) != "input" or p in ("VPWR", "VGND", "VPB", "VNB") or p in CLOCKING:
                continue
            src = through(n)
            d = drv.get(src)
            if d is None:
                bounds[src] = bounds.get(src) or {"id": f"in{len(bounds)}", "net": src, "kind": "const" if src.startswith("1'") else "input"}
                edges.add((bounds[src]["id"], name, p))
                continue
            dn, dp = d
            dc = inst[dn][0]
            if lib[dc]["ff"] or depth >= MAX_DEPTH:
                tag = "flop" if lib[dc]["ff"] else "more"
                key = f"{dn}" if tag == "flop" else f"more:{src}"
                if dn not in keep:
                    bounds[key] = bounds.get(key) or {"id": f"in{len(bounds)}", "net": src, "kind": tag, "inst": dn, "cell": dc}
                    edges.add((bounds[key]["id"], name, p))
                else:
                    edges.add((dn, name, p))
                continue
            edges.add((dn, name, p))
            if dn not in keep:
                keep[dn] = depth + 1
                visit(dn, depth + 1)

    for r in regs:
        keep[r["inst"]] = 0
    for r in regs:
        visit(r["inst"], 0)
    # an edge from a sequencer flip-flop back into the logic: show it as the flop itself, not a boundary
    reg_ids = {r["inst"] for r in regs}
    for k in list(bounds):
        b = bounds[k]
        if b.get("inst") in reg_ids:
            for e in list(edges):
                if e[0] == b["id"]:
                    edges.discard(e); edges.add((b["inst"], e[1], e[2]))
            del bounds[k]
    # a gate's level is its longest path to a sequencer flip-flop (the depth-first walk above only finds one path)
    succ = {}
    for s, d, _ in edges:
        if s in keep:
            succ.setdefault(s, set()).add(d)
    level = {}

    def lev_of(n):
        if n in reg_ids:
            return 0
        if n not in level:
            level[n] = 1 + max((lev_of(d) for d in succ.get(n, ()) if d in keep), default=0)
        return level[n]
    for n in keep:
        keep[n] = lev_of(n)
    cells = []
    for name, lev in keep.items():
        cell, pins = inst[name]
        c = lib[cell]
        cells.append({"id": name, "cell": cell, "short": cell.replace("sky130_fd_sc_hd__", ""), "level": lev,
                      "ff": c["ff"], "func": {p: f for p, f in c["func"].items()},
                      "out": {p: n for p, n in pins.items() if c["pins"].get(p) == "output"},
                      "reg": next((r["bit"] for r in regs if r["inst"] == name), None)})
    return {"regs": regs, "cells": sorted(cells, key=lambda c: (-c["level"], c["id"])),
            "inputs": sorted(bounds.values(), key=lambda b: b["id"]),
            "edges": sorted([list(e) for e in edges]), "buffers_walked": buffers, "max_depth": MAX_DEPTH}


# ----------------------------------------------------------------------------------------- PDK cells
def spice_cells(path, want):
    out, cur = {}, None
    for raw in open(path):
        t = raw.split()
        if not t:
            continue
        if t[0].lower() == ".subckt" and t[1] in want:
            cur = t[1]; out[cur] = {"ports": t[2:], "fets": []}
        elif t[0].lower() == ".ends":
            cur = None
        elif cur and t[0][0] in "XxMm" and len(t) >= 6:
            kv = dict(x.split("=", 1) for x in t[6:] if "=" in x)
            um = lambda v: round(float(v.rstrip("u")) / 1e6, 4)
            out[cur]["fets"].append({"name": t[0], "d": t[1], "g": t[2], "s": t[3], "b": t[4], "model": t[5],
                                     "type": "p" if "pfet" in t[5] else "n", "w": um(kv["w"]), "l": um(kv["l"])})
    return out


def cell_layouts(gds, want):
    sys.path.insert(0, str(ROOT / "tools"))
    import atlas_die
    shapes, _ = atlas_die.gds_cells(gds, set(want))
    names = {(l, d): n for n, l, d in atlas_die.CELL_LAYERS}
    out = {}
    for cell, polys in shapes.items():
        rects = []
        for layer, dt, pts in polys:
            n = names.get((layer, dt))
            if not n:
                continue
            # a polygon as the rectangles it is made of (an L-shaped poly line is two), in um
            for x0, y0, x1, y1 in atlas_die.manhattan_rects(pts):
                rects.append([n, round(x0 / 1000, 3), round(y0 / 1000, 3), round(x1 / 1000, 3), round(y1 / 1000, 3)])
        out[cell] = sorted(rects)
    return out


# ---------------------------------------------------------------------------------------------- main
def sources():
    f = json.loads(FACTS.read_text())["targets"]["tt_tile"]
    run = expand(f["run"])
    pdk_src = next(x["source_file"] for x in f["facts"] if x["name"] == "process / PDK")
    pdk = expand(pdk_src).parent
    return {"netlist": next(iter(sorted((run / "final/pnl").glob("*.pnl.v"))), None) if (run / "final/pnl").exists() else None,
            "liberty": pdk / "libs.ref/sky130_fd_sc_hd/lib/sky130_fd_sc_hd__tt_025C_1v80.lib",
            "spice": pdk / "libs.ref/sky130_fd_sc_hd/spice/sky130_fd_sc_hd.spice",
            "gds": pdk / "libs.ref/sky130_fd_sc_hd/gds/sky130_fd_sc_hd.gds", "run": f["run"]}


def build():
    s = sources()
    for k in ("netlist", "liberty", "spice", "gds"):
        if not s[k] or not pathlib.Path(s[k]).exists():
            return None, f"{k} not present"
    lib = liberty(s["liberty"])
    inst = netlist(s["netlist"])
    g = gates(inst, lib)
    types = sorted({c["cell"] for c in g["cells"]})
    first, lines = rtl_block()
    data = {
        "_comment": "Generated by tools/atlas_lens.py; do not edit.",
        "sources": {"rtl": {"file": rel(RTL), "sha256": sha(RTL)}, "pkg": {"file": rel(PKG), "sha256": sha(PKG)},
                    "netlist": {"file": rel(s["netlist"]), "sha256": sha(s["netlist"]), "run": s["run"]},
                    "liberty": {"file": rel(s["liberty"]), "sha256": sha(s["liberty"])},
                    "spice": {"file": rel(s["spice"]), "sha256": sha(s["spice"])},
                    "gds": {"file": rel(s["gds"]), "sha256": sha(s["gds"])}},
        "rtl": {"file": rel(RTL), "first": first, "lines": lines},
        "fsm": fsm(),
        "gates": g,
        "cells": {},
    }
    sp = spice_cells(s["spice"], set(types))
    lay = cell_layouts(s["gds"], types)
    for t in types:
        c = lib[t]
        data["cells"][t] = {"pins": c["pins"], "func": c["func"], "ff": c["ff"],
                            "fets": sp.get(t, {}).get("fets", []), "ports": sp.get(t, {}).get("ports", []),
                            "layout": lay.get(t, [])}
    return data, None


def main():
    check = "--check" in sys.argv
    data, why = build()
    if data is None:
        if not OUT.exists():
            sys.exit(f"atlas_lens: {rel(OUT)} missing and {why}")
        print(f"atlas-lens: sources not present ({why}); {rel(OUT)} kept as committed")
        return
    text = json.dumps(data, indent=0, separators=(",", ":")) + "\n"
    if check:
        if not OUT.exists() or OUT.read_text() != text:
            sys.exit(f"atlas-lens: {rel(OUT)} differs from its sources -- run: python3 tools/atlas_lens.py")
        print(f"atlas-lens: {rel(OUT)} matches the RTL, the hardened netlist and the PDK")
    else:
        OUT.write_text(text)
        f, g = data["fsm"], data["gates"]
        print(f"atlas_lens: {len(f['states'])} states, {len(f['edges'])} transitions; {len(g['cells'])} gates "
              f"({len(data['cells'])} cell types), {len(g['inputs'])} inputs at the edge; {g['buffers_walked']} buffers walked")


if __name__ == "__main__":
    main()
