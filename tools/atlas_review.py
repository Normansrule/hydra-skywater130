"""The atlas page's design-review deck: the project presented the way a tapeout,
bring-up or FPGA design review is (motivation, block diagram, sign-off, area,
timing, verification plan, FPGA flow, bring-up plan, open items, packaging),
one slide at a time.

Every number on every slide is read here from the repository's own records:
docs/metrics.json, docs/timing.json, docs/atlas/physical.json,
docs/atlas/derived.json and docs/tapeout/facts.json. Each slide names its
evidence level and its source file. Anything without evidence is drawn as
Planned. An engine's slot badge comes from the builds that elaborate its
module, so a GPU added to the OpenFrame chip build changes its badge without
anyone editing this file.
"""
import html
import json
import math
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent


def esc(s):
    return html.escape(str(s), quote=True)


def _load(p):
    f = ROOT / p
    return json.loads(f.read_text()) if f.exists() else None


# ---------------------------------------------------------------------------
# the slot table: engine slot -> the module whose elaboration makes it real
SLOTS = [
    (0, "CPU", "Sixfold RV64, 6 stages", "hydra_engine_cpu", "signal", "CPU_ENGINE"),
    (1, "Vector unit", "4 lanes × 32-bit (not a GPU)", "simd_top", "memory", "SIMD_ENGINE"),
    (2, "Systolic array", "4×4 INT8 TPU", "tpu_top", "compute", "TPU_ENGINE"),
    (3, "Butterflies", "NTT, 4 Barrett units", "ntt", "control", "NTT_ENGINE"),
    (4, "Crypto slot", "latency model", None, "secure", "CRYPTO_ENGINE"),
    (5, "GPU", "Pixelstorm SIMT, 2 SM × 4 warps × 8 lanes", "ps_gpu_top", "compute", "GPU_ENGINE"),
]


def chip_engines():
    """Engine parameters of the system tile the OpenFrame chip's MCU build instantiates (sky130/rtl/hydra_mcu_core.sv)."""
    try:
        import atlas_schematic
        p = atlas_schematic.sys_params()
    except Exception:
        return set()
    neng = int("".join(c for c in p.get("NENG", "5") if c.isdigit()) or 5)
    on = {k for k, v in p.items() if k.endswith("_ENGINE") and v.strip() not in ("0", "")}
    if "GPU_ENGINE" in on and neng < 6:
        on.discard("GPU_ENGINE")
    return on


def fact(f, name, fmt="{}"):
    x = f.get(name)
    if not x:
        return "not recorded"
    v = x["value"]
    try:
        s = fmt.format(v)
    except (ValueError, TypeError):
        s = str(v)
    u = {"um": "µm", "mm2": "mm²"}.get(x.get("unit") or "", x.get("unit") or "")
    return (s + (" " + u if u else "")).strip()


def slot_evidence(derived):
    """For each slot: (short badge, kind, list of builds). Derived from what each build elaborates."""
    out = []
    builds = derived["builds"]
    chip = chip_engines()
    for n, name, what, mod, role, param in SLOTS:
        if param == "CRYPTO_ENGINE" and param in chip:
            what = "SHA-256 engine, no cipher"
        has = [b for b, v in builds.items() if mod and any(m == mod or (mod == "ntt" and "ntt" in m) for m in v["modules"])]
        if param in chip:
            has = ["chip MCU core"] + has
            badge, kind = "OpenFrame chip, MCU core · RTL sim through the pads", "rtl"
        elif "chip" in has:
            badge, kind = "In the OpenFrame chip build · RTL", "rtl"
        elif any(b.startswith("sim-systile") for b in has):
            badge, kind = "System tile · RTL simulation", "rtl"
        elif any(b.startswith("fpga-") for b in has):
            badge, kind = "FPGA image · synthesized", "synth"
        elif mod:
            badge, kind = "Checked block · in no build", "block"
        else:
            badge, kind = "Latency model only", "model"
        out.append({"n": n, "name": name, "what": what, "role": role, "badge": badge, "kind": kind, "builds": has})
    return out


# ---------------------------------------------------------------------------
# figures

def block_diagram(slots):
    W, H = 1000, 470
    o = [f'<svg class="rv-fig rv-block" viewBox="0 0 {W} {H}" role="img" aria-label="Block diagram: host over SPI to the '
         'Mathematical Operation MUX, then the crossbar to six engine slots; each slot is labelled with its evidence.">']
    o.append('<g class="rv-box b-host"><rect x="16" y="195" width="150" height="80" rx="10"/>'
             '<text class="t" x="91" y="229">Host</text><text class="s" x="91" y="251">SPI · ABI v2 descriptor</text></g>')
    o.append('<g class="rv-box b-mom"><rect x="226" y="111" width="230" height="248" rx="12"/>'
             '<text class="t" x="341" y="143">MOM</text><text class="s" x="341" y="163">Mathematical Operation MUX</text>')
    for i, s in enumerate(("features", "eligibility", "cost engine", "select", "scoreboard", "calibrate")):
        y = 187 + i * 27
        o.append(f'<g class="rv-stage"><rect x="248" y="{y}" width="186" height="21" rx="5"/>'
                 f'<text class="s" x="341" y="{y + 15}">{s}</text></g>')
    o.append("</g>")
    o.append('<g class="rv-box b-xbar"><rect x="512" y="20" width="40" height="434" rx="8"/>'
             '<text class="s rot" transform="translate(537 237) rotate(-90)">crossbar</text></g>')
    o.append('<path class="rv-edge" d="M166 235 H226"/><path class="rv-edge" d="M456 235 H512"/>')
    for i, s in enumerate(slots):
        y = 20 + i * 74
        cy = y + 32
        o.append(f'<path class="rv-edge e-{s["kind"]}" d="M552 {cy} H596"/>')
        o.append(f'<g class="rv-slot r-{s["role"]} k-{s["kind"]}"><rect x="596" y="{y}" width="390" height="64" rx="9"/>'
                 f'<text class="n" x="614" y="{y + 21}">{s["n"]} · {esc(s["name"])}</text>'
                 f'<text class="s l" x="614" y="{y + 39}">{esc(s["what"])}</text>'
                 f'<text class="bdg" x="614" y="{y + 56}">{esc(s["badge"])}</text></g>')
    o.append("</svg>")
    return "".join(o)


def donut(parts, label):
    """parts: [(name, value, css class)]; arcs as separate paths so each can be drawn in."""
    tot = sum(v for _, v, _ in parts) or 1
    R, r0, cx, cy = 120, 0, 150, 150
    o = [f'<svg class="rv-fig rv-donut" viewBox="0 0 300 300" role="img" aria-label="{esc(label)}">']
    a = -math.pi / 2
    for name, v, cls in parts:
        da = 2 * math.pi * v / tot
        if da <= 0:
            continue
        a1 = a + da - (0.012 if da > 0.03 else 0)
        large = 1 if a1 - a > math.pi else 0
        x0, y0 = cx + R * math.cos(a), cy + R * math.sin(a)
        x1, y1 = cx + R * math.cos(a1), cy + R * math.sin(a1)
        o.append(f'<path class="arc {cls}" d="M{x0:.2f} {y0:.2f} A{R} {R} 0 {large} 1 {x1:.2f} {y1:.2f}"/>')
        a += da
    o.append(f'<text class="big" x="{cx}" y="{cy + 4}">{tot:,}</text><text class="s" x="{cx}" y="{cy + 28}">logic cells</text></svg>')
    return "".join(o)


def hbars(rows, unit, label, fmt="{:,}"):
    """rows: [(name, value, css class, note)]."""
    mx = max(v for _, v, _, _ in rows) or 1
    o = [f'<div class="rv-bars" role="table" aria-label="{esc(label)}">']
    for name, v, cls, note in rows:
        o.append(f'<div class="rv-bar" role="row"><span class="nm" role="cell">{esc(name)}</span>'
                 f'<span class="tr" role="cell"><i class="{cls}" style="--w:{v / mx:.4f}"></i></span>'
                 f'<span class="v" role="cell">{fmt.format(v)} {esc(unit)}{(" · " + esc(note)) if note else ""}</span></div>')
    o.append("</div>")
    return "".join(o)


# ---------------------------------------------------------------------------
# the slides

def slide(n, total, kicker, title, body, evidence, source, sid):
    return (f'<article class="slide" id="rv-{sid}" aria-roledescription="slide" aria-label="{n} of {total}: {esc(title)}">'
            f'<header class="sl-h"><p class="sl-k"><span>{n:02d} / {total:02d}</span>{esc(kicker)}</p>'
            f'<h3 class="sl-t">{esc(title)}</h3></header><div class="sl-b">{body}</div>'
            f'<footer class="sl-f"><span class="ev">{esc(evidence)}</span><span class="src">{source}</span></footer></article>')


def chip(text, kind):
    return f'<span class="rv-chip k-{kind}">{esc(text)}</span>'


def build(metrics):
    derived = _load("docs/atlas/derived.json")
    phys = _load("docs/atlas/physical.json")
    timing = _load("docs/timing.json")
    facts = _load("docs/tapeout/facts.json")
    if not (derived and phys and timing and facts and metrics):
        return []
    slots = slot_evidence(derived)
    pm = phys["metrics"]
    tt = {f["name"]: f for f in facts["targets"]["tt_tile"]["facts"]}
    of = {f["name"]: f for f in facts["targets"]["openframe_core"]["facts"]}
    run = timing["runs"][-1]
    ver = metrics.get("verification", [])
    S = []

    # 1. title
    tgt = [("Tiny Tapeout tile", "scheduler only", "Hardened · sign-off clean", "gl"),
           ("OpenFrame chip", "CPU, GPU, TPU behind one job interface", "RTL simulated · chip never hardened", "rtl"),
           ("FPGA", "ECP5, Arty A7, Tang Nano 20K, Basys 3", "Synthesized and simulated · no board run yet", "synth")]
    body = ('<div class="rv-title"><p class="rv-lede">A hardware scheduler that costs every engine allowed to run a job, '
            'dispatches to the cheapest and recalibrates from the measured time.</p><div class="rv-targets">' +
            "".join(f'<div class="rv-tg"><b>{esc(a)}</b><span>{esc(b)}</span>{chip(c, k)}</div>' for a, b, c, k in tgt) +
            "</div></div>")
    S.append(("title", "Design review", "HYDRA-130", body, "Status by target, from the evidence table",
              "<code>docs/metrics.json</code>"))

    # 2. motivation and features
    feats = [("Switch by cost", "One 128-bit descriptor; the MUX predicts each engine's time with a roofline model and picks the cheapest eligible one."),
             ("Eligibility before cost", "An engine that cannot run the operation or data type is refused before any cost is compared; no silent fallback."),
             ("Self-calibrating", "Measured completion time moves each engine's factor toward reality (64 = exact)."),
             ("Three targets kept apart", "Tile, chip and FPGA each carry their own evidence; nothing proved for one is claimed for another.")]
    body = '<div class="rv-grid2">' + "".join(f'<div class="rv-card"><b>{esc(a)}</b><p>{esc(b)}</p></div>' for a, b in feats) + "</div>"
    S.append(("motivation", "Motivation and features", "Why a cost-driven MUX", body, "Concept, backed by the slides that follow",
              "<code>README.md</code>"))

    # 3. block diagram
    body = (f'<div class="rv-wide">{block_diagram(slots)}</div>'
            '<ul class="rv-legend">' + "".join(
                f'<li>{chip(s["badge"], s["kind"])} {esc(s["name"])}'
                + (f' <span class="dim">({esc(", ".join(s["builds"][:3]))}{"…" if len(s["builds"]) > 3 else ""})</span>' if s["builds"] else "")
                + "</li>" for s in slots) + "</ul>")
    S.append(("block", "Architecture", "Block diagram: one interface, six slots", body,
              "Each slot's badge is read from what each build elaborates", "<code>docs/atlas/derived.json</code>"))

    # 4. GPU
    g = next(s for s in slots if s["name"] == "GPU")
    gv = [v for v in ver if v.get("target") in ("gpu", "systile-gpu", "systile-cpu", "select-proof")]
    in_chip = any(b.startswith("chip") for b in g["builds"])
    body = ('<div class="rv-split"><div><p>Pixelstorm, a single-instruction multiple-thread (SIMT) GPU: 2 streaming '
            'multiprocessors × 4 warps × 8 lanes, working on a HYDRA scratchpad bank. It is the sixth slot: an INT32 '
            'matrix multiply is costed and sent to it, an INT8 one is kept off it.</p>'
            f'<p>{chip(g["badge"], g["kind"])}</p>'
            f'<p class="dim">{"The OpenFrame chip&#39;s system tile instantiates it." if in_chip else "Not yet in the OpenFrame chip: planned. This badge changes by itself when the chip&#39;s system tile sets GPU_ENGINE."} '
            'Never in the Tiny Tapeout tile.</p></div>'
            '<table class="rv-t"><thead><tr><th>Check</th><th>Result</th><th>Kind</th><th>Command</th></tr></thead><tbody>' +
            "".join(f'<tr><td>{esc(v["what"])}</td><td>{esc(v["result"])}</td><td>{esc(v["kind"])}</td><td><code>make {esc(v["target"])}</code></td></tr>' for v in gv) +
            "</tbody></table></div>")
    S.append(("gpu", "Architecture", "The GPU slot", body, "RTL simulation and a formal proof; no silicon, no board",
              "<code>docs/metrics.json</code>, <code>docs/atlas/derived.json</code>"))

    # 5. tile sign-off (place and route)
    rows = [("Die", fact(tt, "die width x height") + " (" + fact(tt, "die area") + ")", None),
            ("Placed instances", f'{pm.get("design__instance__count", 0):,}', None),
            ("Core utilisation", f'{pm.get("design__instance__utilization", 0) * 100:.1f}%', None),
            ("Worst setup slack", f'{pm.get("timing__setup__ws", 0):+.2f} ns', pm.get("timing__setup__ws", -1) >= 0),
            ("Worst hold slack", f'{pm.get("timing__hold__ws", 0):+.3f} ns', pm.get("timing__hold__ws", -1) >= 0),
            ("Magic DRC", pm.get("magic__drc_error__count"), pm.get("magic__drc_error__count") == 0),
            ("Route DRC", pm.get("route__drc_errors"), pm.get("route__drc_errors") == 0),
            ("LVS errors", pm.get("design__lvs_error__count"), pm.get("design__lvs_error__count") == 0),
            ("Antenna nets", pm.get("antenna__violating__nets"), pm.get("antenna__violating__nets") == 0),
            ("Max slew warnings", pm.get("design__max_slew_violation__count"), pm.get("design__max_slew_violation__count") == 0),
            ("Max capacitance warnings", pm.get("design__max_cap_violation__count"), pm.get("design__max_cap_violation__count") == 0),
            ("Max fanout warnings", tt.get("max fanout violations, all corners", {}).get("value"),
             tt.get("max fanout violations, all corners", {}).get("value") == 0)]
    body = ('<div class="rv-signoff">' + "".join(
        f'<div class="so {"" if ok is None else ("ok" if ok else "warn")}"><span>{esc(a)}</span><b>{esc(b)}</b>'
        f'{"" if ok is None else ("<i>pass</i>" if ok else "<i>open</i>")}</div>' for a, b, ok in rows) + "</div>")
    S.append(("signoff", "Tapeout · Tiny Tapeout tile", "Place and route: sign-off", body,
              f'Recorded tool output, LibreLane run {esc(phys["run"].get("ladder", ""))}', "<code>docs/atlas/physical.json</code>"))

    # 6. area: placed cells by block, and synthesized engine areas
    c = phys["counts"]
    grp = [("Cost engine", ["u_mom.g_shared.u_ce"], "c-compute"), ("Calibration", ["u_mom.u_cal"], "c-control"),
           ("Scoreboard", ["u_mom.u_sb"], "c-memory"), ("MUX core, other", ["u_mom", "u_mom.g_shared", "u_mom.u_feat"], "c-signal"),
           ("Registers and SPI", ["u_regs", "u_spi", "u_rst_sync"], "c-secure"),
           ("Buffers, clock, hold, antenna, tie", ["(buffer)", "(clock)", "(hold)", "(antenna)", "(tie)"], "c-line"),
           ("Logic not attributed", ["(unattributed flop)", "(unattributed logic)"], "c-dim")]
    parts = []
    for name, keys, cls in grp:
        v = sum(n for k, n in c.items() if k.lstrip("~") in keys)
        parts.append((name, v, cls))
    tot = sum(v for _, v, _ in parts) or 1
    inst = pm.get("design__instance__count", 0)
    leg = "".join(f'<li><i class="{cls}"></i>{esc(n)}<b>{v:,}</b><span>{v * 100 / tot:.1f}%</span></li>' for n, v, cls in parts)
    eng = [(e["name"], e["um2"], "c-compute", f'{e["cells"]:,} cells') for e in metrics.get("engines", []) if e.get("um2")]
    body = ('<div class="rv-split"><div class="rv-donutwrap">' + donut(parts, "Placed cells of the hardened tile by block") +
            f'<div><ul class="rv-dl">{leg}</ul><p class="dim sm">Logic cells only: the other {inst - tot:,} of the {inst:,} placed instances are fill, decap and tap cells.</p></div></div><div><h4>Engine areas, synthesized separately</h4>' +
            hbars(eng, "µm²", "Synthesized engine areas") +
            f'<p class="dim">{esc(metrics["tile"].get("method", ""))}. {esc(metrics["tile"].get("caveat", ""))}</p></div></div>')
    S.append(("area", "Tapeout · area analysis", "Where the area goes", body,
              "Recorded tool output (cells by net name) and synthesis estimates (engines)",
              "<code>docs/atlas/physical.json</code>, <code>docs/metrics.json</code>"))

    # 7. timing, nine corners
    cs = run["corners"]
    mx = max(max(abs(x[1]) for x in cs), 1e-9)
    trs = "".join(
        f'<div class="rv-corner"><span class="nm">{esc(x[0])}</span><span class="tr"><i class="{"ok" if x[1] >= 0 else "bad"}" style="--w:{abs(x[1]) / mx:.4f}"></i></span>'
        f'<span class="v">{x[1]:+.2f} ns</span><span class="v">{x[2]:+.3f} ns</span><span class="v">{x[3]:,}</span></div>' for x in cs)
    body = (f'<p>{esc(run["label"])}: period {run["period_ns"]} ns, critical path {run.get("critical_path_ns", "")} ns, '
            f'f<sub>max</sub> at the slow corner {run.get("fmax_slow_MHz", "")} MHz.</p>'
            '<div class="rv-corners" role="table" aria-label="Setup slack, hold slack and slew warnings per corner">'
            '<div class="rv-corner hd" role="row"><span>Corner</span><span>Setup slack</span><span>Setup</span><span>Hold</span><span>Slew</span></div>'
            f"{trs}</div>")
    S.append(("timing", "Tapeout · timing", "Timing across nine corners", body, "Recorded tool output",
              "<code>docs/timing.json</code>"))

    # 8. verification plan
    kinds = {}
    for v in ver:
        kinds[v["kind"]] = kinds.get(v["kind"], 0) + 1
    pick = [v for v in ver if v.get("target") in ("tile", "tile-gl", "diff", "cost-cal", "tpu", "simd", "memboard",
                                                       "dma-mutate", "mom-mutate", "verify", "select-proof", "abi-v2")]
    body = ('<div class="rv-split"><div><div class="rv-kinds">' +
            "".join(f'<span><b>{n}</b>{esc(k)}</span>' for k, n in sorted(kinds.items(), key=lambda kv: -kv[1])) +
            f'</div><p class="dim">{len(ver)} checks in the evidence table; <code>make verify</code> runs the suite. '
            'Testbenches compare against independent Python models; mutation suites must catch every named break.</p></div>'
            '<table class="rv-t"><thead><tr><th>What</th><th>Result</th><th>Kind</th><th>Command</th></tr></thead><tbody>' +
            "".join(f'<tr><td>{esc(v["what"])}</td><td>{esc(v["result"])}</td><td>{esc(v["kind"])}</td><td><code>make {esc(v["target"])}</code></td></tr>' for v in pick) +
            "</tbody></table></div>")
    S.append(("verify", "Verification", "Verification plan and results", body, "Simulation, gate level, formal and mutation",
              "<code>docs/metrics.json</code>"))

    # 9. FPGA flow and images
    flow = [("RTL", "SystemVerilog, the same sources as simulation", "done"), ("Synthesis", "yosys", "done"),
            ("Place and route", "nextpnr-ecp5", "done"), ("Bitstream", "ecppack", "done"),
            ("Board", "load, serial and JTAG host paths", "planned")]
    imgs = [(b["plan"], b["luts"], "c-signal", f'{b["ffs"]:,} FF · {b["fmax"]:.1f} MHz') for b in metrics.get("boards", [])]
    body = ('<ol class="rv-flow">' + "".join(f'<li class="{st}"><b>{esc(a)}</b><span>{esc(b)}</span>{chip("Planned" if st == "planned" else "Tool output", "plan" if st == "planned" else "synth")}</li>' for a, b, st in flow) +
            '</ol><h4>ECP5 images: LUTs, flip-flops and f<sub>max</sub> from nextpnr</h4>' + hbars(imgs, "LUT", "ECP5 images") +
            '<p class="dim">No HYDRA image has run on a real board yet. The Basys 3 image is simulated only; its bitstream needs Vivado or openXC7.</p>')
    S.append(("fpga", "FPGA", "FPGA flow and images", body, "Recorded tool output (nextpnr); hardware not yet",
              "<code>docs/metrics.json</code>, <code>plans/*.yaml</code>"))

    # 10. bring-up plan
    steps = [("Power and clocks", "Supplies within limits, clock present on its pin, current within budget."),
             ("Reset and straps", "Reset releases cleanly; the strap window samples the mode pins once."),
             ("Signs of life", "SPI read of the identity register; register write then read back."),
             ("One dispatch", "Send the recorded crossover descriptors; the 4×4×4 job must go to the vector unit, the 8×8×8 one to the array."),
             ("Calibration", "Report completions; each engine's factor must move as the recorded run says."),
             ("Engines and stress", "Every engine against its Python model; back-to-back jobs; refusals.")]
    have = {"Signs of life": "selftest", "One dispatch": "memboard"}
    import atlas_runbook
    book = atlas_runbook.steps()
    body = ('<ol class="rv-steps">' + "".join(
        f'<li><b>{esc(a)}</b><span>{esc(b)}</span>{chip("Planned · no silicon, no board yet", "plan")}'
        + (f'<em>Rehearsed in simulation: <code>make {have[a]}</code></em>' if a in have else "") + "</li>" for a, b in steps) +
            '</ol><p class="dim">The FPGA images come first: the same host scripts (<code>tools/hydra_host.py</code>) over UART or JTAG, '
            'so the bring-up procedure is debugged before any silicon arrives.</p>')
    if book:      # the chip's own plan, once it is in the tree
        sim = sum(atlas_runbook.kind(s)[0] == "rtl" for s in book)
        body = ('<ol class="rv-run">' + "".join(
            f'<li class="{atlas_runbook.kind(s)[0]}"><i>{s["n"]}</i><b>{atlas_runbook.md(s["step"][0].upper() + s["step"][1:])}</b>'
            f'<span>{atlas_runbook.md(s["ok"][0].upper() + s["ok"][1:])}</span></li>' for s in book) +
                f'</ol><p class="dim">Each step shows what counts as a pass. The {sim} with a solid edge are rehearsed in simulation; the others need '
                'the board or the chip. <a class="textlink" href="#manufacturing">Open the runbook</a> for how to do each one.</p>')
    S.append(("bringup", "Bring-up", "Bring-up plan", body, "Planned; each step's simulation rehearsal is named",
              "<code>docs/bringup/chip-bringup.md</code>" if book else "<code>docs/FPGA_BRINGUP.md</code>"))

    # 11. the bring-up board each pad needs, derived from the pad plan
    try:
        import atlas_schematic
        plan = atlas_schematic.pad_plan()
        addr = atlas_schematic.i2c_addr()
    except SystemExit:
        plan, addr = [], "?"
    if plan:
        def pads(name):
            r = next((x for x in plan if x[2] == name), None)
            return (str(r[0]) if r[0] == r[1] else f"{r[0]}–{r[1]}") if r else "?"
        vio = fact(of, "I/O pad supply (VDDIO)", "{:g}")
        vcc = fact(of, "core supply (standard cells VPWR)", "{:g}")
        conns = [
            ("Power", "VDDIO, VCCD, VSS", f"I/O supply {vio}, core supply {vcc}, from the PDK. Both rails need a current meter for step 1.", "signal"),
            ("Clock", f"pad {pads('clk')}", "A free-running clock into the pad. Everything, the I2C target included, runs from it.", "control"),
            ("Reset", f"pad {pads('rst_n')}", "Active low and asynchronous, ANDed with the harness power-on resets: a button with a pull-up.", "danger"),
            ("Connect strap", f"pad {pads('connect')}", "A jumper. Low keeps every pad an input so a faulty board can be probed; high connects the tile.", "control"),
            ("SPI host", "pads 3, 4, 5, 11", "SCK, COPI, CSn in; CIPO out. The register map and the job interface, from tools/hydra_host.py.", "signal"),
            ("I2C host", f"pads {pads('i2c_scl')}, {pads('i2c_sda')}", f"Target at {addr}. SDA is open drain (it only ever drives 0), so the board must pull both lines up.", "memory"),
            ("Tile pins", f"pads {pads('uo_out[7:0]')}, {pads('uio[7:0]')}", "Status and engine-busy outputs: a logic-analyser header.", "compute"),
            ("GPIO", f"pads {pads('gpio[14:0]')}", "Inputs after reset. With I2C OWNER set, pad 29 carries the CPU's serial output and 30 to 43 " + ("its other pins: serial in, SPI controller, pulse-width outputs and general I/O." if atlas_schematic.cpu_drives_gpio() else "its LEDS."), "secure"),
        ]
        body = ('<div class="rv-hook">' + "".join(
            f'<div class="hk r-{r}"><b>{esc(a)}</b><code>{esc(b)}</code><span>{esc(c)}</span></div>' for a, b, c, r in conns) +
            '</div><p class="dim">Each line is derived from the RTL pad plan, which the build reads from the source. '
            'No board has been designed yet: no component values are chosen here.</p>' + chip("Planned · board not designed", "plan"))
        S.append(("board", "Bring-up", "What the bring-up board must provide", body,
                  "Derived from the RTL pad plan; the board is planned", "<code>sky130/rtl/hydra_openframe_top.sv</code>"))

    # 11. packaging and the two silicon targets
    import atlas_schematic as _as
    stale = _as.core_run_note()
    rows = [("Tiny Tapeout slot", fact(tt, "Tiny Tapeout 4x4 slot"), "TT spec"),
            ("Tile die area", fact(tt, "die area"), "tool output"),
            ("Tile package", fact(tt, "package"), "TT spec"),
            ("OpenFrame core, as laid out", fact(of, "die width x height"), "tool output"),
            ("Core IP", fact(of, "additional IP inside the core"), "tool output"),
            ("Chip I/O", fact(of, "chip I/O (OpenFrame)"), "tool output"),
            ("I/O pad pitch", fact(of, "I/O pad pitch (most common centre-to-centre spacing)", "{:g}"), "upstream file"),
            ("Core / I/O supply", fact(of, "core supply (standard cells VPWR)", "{:g}") + " / " + fact(of, "I/O pad supply (VDDIO)", "{:g}"), "PDK file"),
            ("Core sign-off (that run)", "DRC " + fact(of, "Magic DRC") + ", LVS " + fact(of, "LVS errors") + ", setup "
             + fact(of, "worst setup slack, all corners", "{:+.2f}") + "; warnings: slew " + fact(of, "max slew violations, all corners", "{:,}")
             + ", capacitance " + fact(of, "max capacitance violations, all corners", "{:,}")
             + ", fanout " + fact(of, "max fanout violations, all corners", "{:,}"), "tool output")]
    body = ('<table class="rv-t rv-kv"><tbody>' + "".join(
        f'<tr><th>{esc(a)}</th><td>{esc(b)}</td><td>{chip(k, "gl" if k == "tool output" else "block")}</td></tr>' for a, b, k in rows) +
            '</tbody></table>' + (f'<p class="rv-warn">{esc(stale)}</p>' if stale else '') + '<p class="dim">The full OpenFrame chip has never been hardened: no gate-level netlist, timing sign-off, DRC or LVS for the whole chip.</p>')
    S.append(("package", "Tapeout · manufacturing", "Die, pads and supplies", body, "Tool output, PDK and upstream files",
              "<code>docs/tapeout/facts.json</code>"))

    # 12. open items
    # the list also keeps the history of tile runs; what is open there is the last run's warning count
    pend = [p.split(". ")[0].rstrip(".") + "." for p in metrics.get("pending", []) if not re.match(r"v3\.\d+ |Slew:", p)]
    if run.get("slew_violations"):
        pend.insert(0, f'Tiny Tapeout tile {run["version"]}: {run["slew_violations"]:,} slew warnings left at the slow corners.')
    body = '<ul class="rv-open">' + "".join(f'<li>{re.sub(chr(96) + "([^" + chr(96) + "]+)" + chr(96), r"<code>\1</code>", esc(p))}</li>' for p in pend) + "</ul>"
    S.append(("open", "Risks", "Open items", body, "From the evidence table's pending list", "<code>docs/metrics.json</code>"))
    return S


def section(metrics):
    S = build(metrics)
    if not S:
        return ""
    n = len(S)
    slides = "".join(slide(i + 1, n, k, t, b, e, s, sid) for i, (sid, k, t, b, e, s) in enumerate(S))
    thumbs = "".join(f'<li><button type="button" data-i="{i}" aria-label="Slide {i + 1}: {esc(t)}"><span>{i + 1:02d}</span>{esc(t)}</button></li>'
                     for i, (_, _, t, _, _, _) in enumerate(S))
    return f"""
<section class="panel" id="review" aria-labelledby="h-review"><div class="wrap">
  <p class="eyebrow">Design review</p>
  <h2 id="h-review">HYDRA-130, presented as a design review</h2>
  <p class="muted">Tapeout, bring-up and FPGA, slide by slide. Every figure is read from the repository's records and each
  slide names its evidence; anything without evidence is marked <b>Planned</b>. Use the arrow keys, or present it full screen.</p>
  <div class="deck" id="deck">
    <div class="deck-bar"><button type="button" class="dk-prev" aria-label="Previous slide">‹</button>
      <span class="dk-n" aria-live="polite">1 / {n}</span>
      <button type="button" class="dk-next" aria-label="Next slide">›</button>
      <span class="dk-prog" aria-hidden="true"><i></i></span>
      <button type="button" class="dk-full">Present</button></div>
    <div class="slides">{slides}</div>
    <ol class="thumbs" aria-label="Slides">{thumbs}</ol>
  </div>
</div></section>
"""


CSS = r"""
/* ---- design review deck ---- */
.deck{margin:var(--sp-4) 0 var(--sp-6);position:relative}
.deck-bar{display:flex;align-items:center;gap:10px;margin-bottom:10px}
.deck-bar button{font:600 var(--fs-1) var(--sans);color:var(--ink);background:var(--surface);border:1px solid var(--line);border-radius:999px;min-width:40px;min-height:36px;padding:0 14px;cursor:pointer}
.deck-bar button:hover{border-color:var(--control)}
.dk-n{font:600 var(--fs-1) var(--mono);color:var(--ink2);min-width:4.5em;text-align:center}
.dk-prog{flex:1;height:3px;background:var(--line);border-radius:3px;overflow:hidden}.dk-prog i{display:block;height:100%;width:100%;background:linear-gradient(90deg,var(--control),var(--signal));transform-origin:0 50%;transform:scaleX(var(--p,0));transition:transform .5s var(--m-spring,ease)}
.slides{display:grid;gap:var(--sp-4)}
.slide{position:relative;background:var(--raised);border:1px solid var(--line);border-radius:16px;padding:clamp(18px,3vw,44px);display:flex;flex-direction:column;gap:var(--sp-3);overflow:hidden;isolation:isolate}
.slide::before{content:"";position:absolute;inset:0;z-index:-1;background:radial-gradient(1200px 400px at 110% -10%,color-mix(in srgb,var(--control) 14%,transparent),transparent 60%),radial-gradient(800px 300px at -10% 120%,color-mix(in srgb,var(--signal) 12%,transparent),transparent 60%)}
.deck.js .slides{display:block}
.deck.js .slide{display:none;min-height:min(640px,calc(100svh - 220px))}
.deck.js .slide.on{display:flex}
@media (min-width:1000px){.deck.js .slide{min-height:600px}}
.sl-k{margin:0;font:600 var(--fs-1) var(--mono);letter-spacing:.08em;text-transform:uppercase;color:var(--ink2);display:flex;gap:12px}
.sl-k span{color:var(--control)}
.sl-t{margin:4px 0 0;font-size:clamp(1.5rem,3vw,2.6rem);line-height:1.05;letter-spacing:-.01em}
.sl-b{flex:1;min-height:0;overflow:auto}
.slide .sl-f{background:none;margin:0;min-height:0;padding-bottom:0}
.sl-f{display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap;font-size:var(--fs-1);color:var(--ink2);border-top:1px solid var(--line);padding-top:10px}
.sl-f .ev::before{content:"Evidence · ";font-weight:600;color:var(--ink)}
.rv-chip{display:inline-block;font:600 12px/1 var(--sans);padding:5px 9px;border-radius:999px;border:1px solid;white-space:nowrap;vertical-align:middle}
.rv-chip.k-gl{color:var(--ok);border-color:var(--ok);background:var(--memory-t)}
.rv-chip.k-rtl{color:var(--signal);border-color:var(--signal);background:var(--signal-t)}
.rv-chip.k-synth{color:var(--compute);border-color:var(--compute);background:var(--compute-t)}
.rv-chip.k-block,.rv-chip.k-model{color:var(--ink2);border-color:var(--line);background:var(--surface)}
.rv-chip.k-plan{color:var(--control);border-color:var(--control);border-style:dashed;background:transparent}
.rv-lede{font-size:clamp(1.1rem,2vw,1.6rem);max-width:46ch;margin:0 0 var(--sp-4)}
.rv-targets{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:var(--sp-3)}
.rv-tg{display:flex;flex-direction:column;gap:8px;padding:var(--sp-3);border-radius:12px;background:var(--surface);border:1px solid var(--line)}
.rv-tg b{font-size:var(--fs-3)}.rv-tg span{color:var(--ink2)}
.rv-grid2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:var(--sp-3)}
.rv-card{padding:var(--sp-3);border-radius:12px;background:var(--surface);border-left:3px solid var(--control)}
.rv-card b{font-size:var(--fs-3)}.rv-card p{margin:6px 0 0;color:var(--ink2)}
.rv-split{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.2fr);gap:var(--sp-4);align-items:start}
.rv-wide{overflow-x:auto}
.rv-fig{display:block;width:100%;height:auto}
.rv-block{min-width:720px}
.rv-fig text{font-family:var(--sans);fill:var(--ink)}
.rv-fig .t{font-size:20px;font-weight:700;text-anchor:middle}.rv-fig .s{font-size:13px;fill:var(--ink2);text-anchor:middle}
.rv-fig .s.l{text-anchor:start}.rv-fig .n{font-size:15px;font-weight:700}
.rv-fig .bdg{font-size:12px;font-weight:600;fill:var(--ink2)}
.rv-box rect{fill:var(--surface);stroke:var(--line);stroke-width:1.5}
.b-mom rect:first-child{stroke:var(--control);stroke-width:2}
.rv-stage rect{fill:var(--bg);stroke:var(--line)}
.b-xbar rect{fill:var(--control-t);stroke:var(--control)}
.rv-edge{fill:none;stroke:var(--ink2);stroke-width:2}
.rv-edge.e-model,.rv-edge.e-block{stroke-dasharray:4 5;stroke:var(--line)}
.rv-slot rect{fill:var(--surface);stroke:var(--line);stroke-width:1.5}
.rv-slot.k-rtl rect{stroke:var(--signal)}.rv-slot.k-synth rect{stroke:var(--compute)}
.rv-slot.k-model rect,.rv-slot.k-block rect{stroke-dasharray:5 5}
.rv-slot.k-rtl .bdg{fill:var(--signal)}.rv-slot.k-synth .bdg{fill:var(--compute)}
.rv-legend{list-style:none;padding:0;margin:var(--sp-2) 0 0;display:grid;grid-template-columns:repeat(auto-fill,minmax(340px,1fr));gap:8px 16px;font-size:var(--fs-1)}
.rv-legend .rv-chip{white-space:normal;max-width:100%;margin-bottom:3px}
.dim{color:var(--ink2)}.slide .dim{font-size:var(--fs-1)}
.rv-t{width:100%;border-collapse:collapse;font-size:var(--fs-1)}
.rv-t th,.rv-t td{text-align:left;padding:7px 8px;border-bottom:1px solid var(--line);vertical-align:top}
.rv-t thead th{color:var(--ink2);font-weight:600}
.rv-kv th{width:32%;color:var(--ink2);font-weight:600}
.rv-signoff{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:10px}
.so{position:relative;padding:12px 14px;border-radius:10px;background:var(--surface);border:1px solid var(--line);display:flex;flex-direction:column;gap:2px}
.so span{font-size:var(--fs-1);color:var(--ink2)}.so b{font-size:var(--fs-3);font-variant-numeric:tabular-nums}
.so i{position:absolute;top:10px;right:12px;font:700 11px var(--mono);text-transform:uppercase;font-style:normal}
.so.ok{border-color:var(--ok)}.so.ok i{color:var(--ok)}.so.warn{border-color:var(--control)}.so.warn i{color:var(--control)}
.rv-donutwrap{display:grid;grid-template-columns:minmax(160px,240px) 1fr;gap:var(--sp-3);align-items:center}
.rv-donut .arc{fill:none;stroke-width:34}
.rv-donut .big{font-size:30px;font-weight:800;text-anchor:middle}
.c-compute{stroke:var(--compute);background:var(--compute)}.c-control{stroke:var(--control);background:var(--control)}
.c-memory{stroke:var(--memory);background:var(--memory)}.c-signal{stroke:var(--signal);background:var(--signal)}
.c-secure{stroke:var(--secure);background:var(--secure)}.c-line{stroke:var(--line);background:var(--line)}.c-dim{stroke:var(--dim);background:var(--dim)}
.rv-dl{list-style:none;margin:0;padding:0;font-size:var(--fs-1)}
.rv-dl li{display:grid;grid-template-columns:12px 1fr auto 4em;gap:8px;align-items:center;padding:3px 0}
.rv-dl i{width:12px;height:12px;border-radius:3px}.rv-dl b{font-variant-numeric:tabular-nums}.rv-dl span{text-align:right;color:var(--ink2)}
.rv-bars{display:grid;gap:8px}
.rv-bar,.rv-corner{display:grid;grid-template-columns:minmax(90px,140px) 1fr 17em;gap:10px;align-items:center;font-size:var(--fs-1)}
.rv-bar .tr,.rv-corner .tr{height:14px;background:var(--bg);border-radius:7px;overflow:hidden}
.rv-bar .tr i,.rv-corner .tr i{display:block;height:100%;width:100%;border-radius:7px;transform-origin:0 50%;transform:scaleX(var(--w))}
.rv-bar .v,.rv-corner .v{font-variant-numeric:tabular-nums;white-space:nowrap}
.rv-corners{display:grid;gap:6px}
.rv-corner{grid-template-columns:minmax(120px,170px) 1fr 6em 6em 4em}
.rv-corner.hd{color:var(--ink2);font-weight:600}
.rv-corner .nm{font-family:var(--mono);font-size:12px}
.rv-corner .ok{background:var(--ok)}.rv-corner .bad{background:var(--danger)}
.rv-kinds{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:var(--sp-2)}
.rv-kinds span{display:flex;flex-direction:column;padding:10px 12px;border-radius:10px;background:var(--surface);border:1px solid var(--line);font-size:12px;color:var(--ink2);min-width:92px}
.rv-kinds b{font-size:22px;color:var(--ink)}
.rv-flow{list-style:none;padding:0;margin:0 0 var(--sp-3);display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:0}
.rv-flow li{position:relative;padding:12px 22px 12px 18px;background:var(--surface);display:flex;flex-direction:column;gap:6px;clip-path:polygon(0 0,calc(100% - 14px) 0,100% 50%,calc(100% - 14px) 100%,0 100%,14px 50%)}
.rv-flow li:first-child{clip-path:polygon(0 0,calc(100% - 14px) 0,100% 50%,calc(100% - 14px) 100%,0 100%)}
.rv-flow li span{font-size:12px;color:var(--ink2)}.rv-flow li .rv-chip{align-self:flex-start}.rv-flow li.planned{background:var(--control-t)}
.rv-steps{list-style:none;counter-reset:s;padding:0;margin:0;display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:var(--sp-3)}
.rv-steps li{counter-increment:s;position:relative;padding:14px 14px 14px 52px;border-radius:12px;background:var(--surface);border:1px dashed var(--line);display:flex;flex-direction:column;gap:6px}
.rv-steps li::before{content:counter(s);position:absolute;left:14px;top:12px;width:28px;height:28px;border-radius:50%;display:grid;place-items:center;font:700 14px var(--mono);background:var(--control-t);color:var(--control)}
.rv-run{list-style:none;padding:0;margin:0;display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,230px),1fr));gap:10px}
.rv-run li{display:grid;grid-template-columns:auto 1fr;gap:2px 10px;padding:10px 12px;border-radius:10px;background:var(--surface);border:1px dashed var(--line);align-content:start}
.rv-run+.dim{margin-top:var(--sp-3)}.rv-run li.rtl{border:1px solid var(--signal)}.rv-run i{font:700 13px/1.5 var(--mono);color:var(--control)}.rv-run b{font-size:var(--fs-2)}.rv-run span{grid-column:1/-1;color:var(--ink2);font-size:13px;line-height:1.4;overflow-wrap:anywhere}
.rv-warn{margin:var(--sp-3) 0 0;padding:10px 14px;border-radius:10px;background:var(--danger-t);color:var(--ink)}
.rv-steps span{color:var(--ink2);font-size:var(--fs-1)}.rv-steps em{font-size:12px;color:var(--signal);font-style:normal}
.rv-hook{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin-bottom:var(--sp-2)}
.hk{display:flex;flex-direction:column;gap:5px;padding:12px 14px;border-radius:10px;background:var(--surface);border:1px solid var(--line);border-top:3px solid var(--line)}
.hk code{font-size:12px;color:var(--ink)}.hk span{font-size:var(--fs-1);color:var(--ink2)}
.hk.r-signal{border-top-color:var(--signal)}.hk.r-control{border-top-color:var(--control)}.hk.r-danger{border-top-color:var(--danger)}
.hk.r-memory{border-top-color:var(--memory)}.hk.r-compute{border-top-color:var(--compute)}.hk.r-secure{border-top-color:var(--secure)}
@media (max-width:1100px){.rv-hook{grid-template-columns:repeat(2,minmax(0,1fr))}}@media (max-width:600px){.rv-hook{grid-template-columns:1fr}}
.rv-open{margin:0;padding-left:1.2em;display:grid;gap:8px;columns:2}
.thumbs{list-style:none;padding:0;margin:12px 0 0;display:none;gap:6px;overflow-x:auto;scrollbar-width:thin}
.deck.js .thumbs{display:flex}
.thumbs button{display:flex;flex-direction:column;align-items:flex-start;gap:2px;min-width:132px;max-width:160px;text-align:left;padding:8px 10px;border-radius:8px;border:1px solid var(--line);background:var(--surface);color:var(--ink2);font:12px/1.25 var(--sans);cursor:pointer}
.thumbs button span{font:700 11px var(--mono);color:var(--dim)}
.thumbs button[aria-current="true"]{border-color:var(--control);color:var(--ink)}.thumbs button[aria-current="true"] span{color:var(--control)}
.deck:fullscreen{background:var(--bg);padding:24px;display:flex;flex-direction:column;margin:0}
.deck:fullscreen .slides{flex:1;display:grid;place-items:center}
.deck:fullscreen .slide.on{width:min(100%,calc((100vh - 150px) * 16 / 9));aspect-ratio:16/9;min-height:0}
@media (max-width:900px){.rv-chip{white-space:normal;max-width:100%;line-height:1.25}.rv-bar{grid-template-columns:1fr;gap:2px}.rv-bar .v{white-space:normal}.rv-split,.rv-donutwrap,.rv-grid2{grid-template-columns:1fr}.rv-targets,.rv-steps{grid-template-columns:1fr}
 .rv-flow{grid-template-columns:1fr}.rv-flow li,.rv-flow li:first-child{clip-path:none;border-radius:8px;margin-bottom:4px}.rv-open{columns:1}
 .rv-corner{grid-template-columns:minmax(100px,1fr) 1fr 5.5em;font-size:12px}.rv-corner > :nth-child(4),.rv-corner > :nth-child(5){display:none}}
@media print{.deck.js .slide{display:flex!important;break-inside:avoid;aspect-ratio:auto}.deck-bar,.thumbs{display:none!important}}
"""

JS = r"""
(()=>{
// the design-review deck: one slide at a time, arrow keys, thumbnails, full screen; each slide builds in with anime.js
const deck=document.getElementById('deck');if(!deck)return;
const A=window.anime,RM=matchMedia('(prefers-reduced-motion: reduce)');
const sl=[...deck.querySelectorAll('.slide')],th=[...deck.querySelectorAll('.thumbs button')];
const num=deck.querySelector('.dk-n'),prog=deck.querySelector('.dk-prog');let cur=-1;
deck.classList.add('js');
function intro(s,dir){if(!A||RM.matches)return;
  const q=x=>[...s.querySelectorAll(x)];
  A.animate(s.querySelector('.sl-h'),{opacity:[0,1],translateX:[dir*40,0],duration:600,ease:'outExpo'});
  A.animate(q('.sl-b > * > *, .sl-b > ol > li, .sl-b > ul > li, .rv-signoff > *, .rv-hook > *'),{opacity:[0,1],translateY:[18,0],duration:700,ease:'outExpo',delay:A.stagger(45,{start:120})});
  const edges=q('.rv-edge, .arc');if(edges.length)A.animate(A.svg.createDrawable(edges),{draw:['0 0','0 1'],duration:900,ease:'inOutQuad',delay:A.stagger(70,{start:200})});
  const boxes=q('.rv-box, .rv-slot');if(boxes.length)A.animate(boxes,{opacity:[0,1],scale:[.92,1],duration:600,ease:'outBack(1.4)',delay:A.stagger(60,{start:150})});
  const bars=q('.rv-bar .tr i, .rv-corner .tr i');if(bars.length)A.animate(bars,{scaleX:[0,el=>+getComputedStyle(el).getPropertyValue('--w')||0],duration:1000,ease:'outExpo',delay:A.stagger(55,{start:250})});
  q('.so b, .rv-kinds b, .rv-donut .big').forEach(b=>{const t=b.textContent,m=t.match(/^([+-]?)([\d,]*\.?\d+)(.*)$/);if(!m)return;
    const v=parseFloat(m[2].replace(/,/g,'')),dp=(m[2].split('.')[1]||'').length,o={v:0};
    A.animate(o,{v,duration:1100,ease:'outExpo',delay:250,onUpdate:()=>{b.textContent=m[1]+o.v.toLocaleString('en-US',{minimumFractionDigits:dp,maximumFractionDigits:dp})+m[3]},onComplete:()=>{b.textContent=t}})})}
function go(i,focus){i=Math.max(0,Math.min(sl.length-1,i));if(i===cur)return;const dir=i>cur?1:-1;
  sl.forEach((s,k)=>s.classList.toggle('on',k===i));th.forEach((b,k)=>b.setAttribute('aria-current',k===i?'true':'false'));
  num.textContent=(i+1)+' / '+sl.length;prog.style.setProperty('--p',((i+1)/sl.length).toFixed(3));
  const t=th[i];if(t&&t.scrollIntoView&&cur>=0)t.scrollIntoView({block:'nearest',inline:'center',behavior:RM.matches?'auto':'smooth'});
  cur=i;intro(sl[i],dir);if(focus)sl[i].focus({preventScroll:true})}
sl.forEach(s=>s.tabIndex=-1);
deck.querySelector('.dk-prev').onclick=()=>go(cur-1);deck.querySelector('.dk-next').onclick=()=>go(cur+1);
th.forEach((b,k)=>b.onclick=()=>go(k));
const full=deck.querySelector('.dk-full');
full.onclick=()=>{if(document.fullscreenElement)document.exitFullscreen();else if(deck.requestFullscreen)deck.requestFullscreen()};
document.addEventListener('fullscreenchange',()=>{full.textContent=document.fullscreenElement===deck?'Exit':'Present'});
if(!deck.requestFullscreen)full.hidden=true;
document.addEventListener('keydown',e=>{if(e.altKey||e.ctrlKey||e.metaKey)return;
  const p=document.getElementById('review');if(!p||p.hidden||!p.offsetParent)return;
  const tag=(e.target.tagName||'').toLowerCase();if(tag==='input'||tag==='select'||tag==='textarea')return;
  if(e.key==='ArrowRight'||e.key==='PageDown'){go(cur+1);e.preventDefault()}
  else if(e.key==='ArrowLeft'||e.key==='PageUp'){go(cur-1);e.preventDefault()}
  else if(e.key==='Home'){go(0);e.preventDefault()}else if(e.key==='End'){go(sl.length-1);e.preventDefault()}});
// swipe on touch screens
let sx=null;deck.addEventListener('touchstart',e=>{sx=e.touches[0].clientX},{passive:true});
deck.addEventListener('touchend',e=>{if(sx==null)return;const dx=e.changedTouches[0].clientX-sx;if(Math.abs(dx)>60)go(cur+(dx<0?1:-1));sx=null},{passive:true});
// replay the first slide's build the first time the tab is opened
go(0);let seen=false;addEventListener('hashchange',()=>{if(location.hash==='#review'&&!seen){seen=true;const i=cur;cur=-1;go(i)}});
addEventListener('beforeprint',()=>sl.forEach(s=>s.classList.add('on')));
})();
"""
