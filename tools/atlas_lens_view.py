"""
atlas_lens_view.py -- the Lens tab: the sequencer as a state machine, as RTL, as gates and as transistors, linked.

Draws docs/atlas/lens.json (written by tools/atlas_lens.py). Every shape stands for something in that file: a
state, a transition, an RTL line, a netlist gate, a PDK transistor or a PDK layout rectangle. Nothing is drawn
that the file does not contain; the values shown on the gates are computed in the browser from the selected
state with the gates' Liberty functions, and are "X" wherever they depend on logic outside the view.
"""
import html as H
import json
import math
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
LENS = ROOT / "docs/atlas/lens.json"
esc = lambda s: H.escape(str(s), quote=True)


def load():
    return json.loads(LENS.read_text()) if LENS.exists() else None


def clean(net):
    n = net.lstrip("\\").strip()
    n = re.sub(r"^u_mom\.(g_shared\.)?", "", n)
    n = re.sub(r"^u_regs\.", "regs.", n)
    return n


# ------------------------------------------------------------------------------------------- state machine
def fsm_svg(L):
    F = L["fsm"]
    st = {s["id"]: s for s in F["states"]}
    W, Hh, nw, nh = 1000, 262, 128, 46
    pos = {}
    pos[F["reset"]] = (24, 96)
    for s in F["states"]:
        if s["eval_busy"]:
            pos[s["id"]] = (212 + s["idx"] * 156, 26 if s["phase"] == 0 else 160)
    o = ['<svg viewBox="0 0 %d %d" class="lz-fsm" role="group" aria-label="The sequencer as a state machine">' % (W, Hh),
         '<defs><marker id="lz-ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">'
         '<path d="M0 0L10 5L0 10z" class="lz-ahp"/></marker></defs>']
    for k, e in enumerate(F["edges"]):
        a, b = pos[e["from"]], pos[e["to"]]
        ax, ay, bx, by = a[0], a[1], b[0], b[1]
        if e["from"] == e["to"]:                                 # IDLE waits: a loop over its top
            d = f"M{ax + 34} {ay}V{ay - 26}H{ax + 94}V{ay - 4}"
        elif st[e["to"]]["eval_busy"] == 0:                       # the last capture returns to IDLE, under the row
            d = f"M{ax + nw / 2} {ay + nh}V{Hh - 26}H{bx + nw / 2}V{by + nh + 4}"
        elif st[e["from"]]["eval_busy"] == 0:                     # IDLE starts the sweep
            d = f"M{ax + nw} {ay + nh / 2}H{(ax + nw + bx) / 2}V{by + nh / 2}H{bx - 4}"
        elif st[e["from"]]["phase"] == 0:                         # present -> capture, straight down
            d = f"M{ax + nw / 2} {ay + nh}V{by - 4}"
        else:                                                     # capture -> next engine's present
            mx = ax + nw + 14
            d = f"M{ax + nw} {ay + nh / 2}H{mx}V{by + nh / 2}H{bx - 4}"
        o.append(f'<path class="lz-edge" id="lz-e{k}" data-edge="{k}" d="{d}" marker-end="url(#lz-ah)"/>')
    for s in F["states"]:
        x, y = pos[s["id"]]
        sub = ("eval_busy 0" if not s["eval_busy"] else f'idx {s["idx"]} · phase {s["phase"]}')
        o.append(f'<g class="lz-state" id="lz-{s["id"]}" data-state="{s["id"]}" tabindex="0" role="button" '
                 f'aria-label="State {esc(s["name"])}: {esc(sub)}">'
                 f'<rect x="{x}" y="{y}" width="{nw}" height="{nh}" rx="23"/>'
                 f'<text x="{x + nw / 2}" y="{y + 20}" class="lz-sn">{esc(s["name"])}</text>'
                 f'<text x="{x + nw / 2}" y="{y + 36}" class="lz-ss">{esc(sub)}</text></g>')
    o.append(f'<text x="24" y="{Hh - 4}" class="lz-cap">Found by running the RTL block in Icarus for every register value '
             f'and input ({F["explored"]} cases) and walking from reset.</text>')
    return "".join(o) + "</svg>"


# ------------------------------------------------------------------------------------------------------ RTL
def rtl_html(L):
    R, F = L["rtl"], L["fsm"]
    br = {e["line"] for e in F["edges"]}
    rows = []
    for k, line in enumerate(R["lines"]):
        n = R["first"] + k
        cls = "lz-l" + (" lz-br" if n in br else "")
        code = esc(line)
        for r in F["regs"]:
            code = re.sub(rf"\b({r})\b", r'<b class="lz-reg" data-reg="\1">\1</b>', code)
        act = ' tabindex="0" role="button"' if n in br else ""
        rows.append(f'<div class="{cls}" id="lz-l{n}" data-line="{n}"{act}>'
                    f'<span class="lz-ln">{n}</span><code>{code}</code></div>')
    return (f'<div class="lz-rtl" aria-label="RTL, {esc(R["file"])}, lines {R["first"]} to {R["first"] + len(R["lines"]) - 1}">'
            + "".join(rows) + "</div>")


# ---------------------------------------------------------------------------------------------------- gates
INV_OUT = re.compile(r"^(nand|nor|inv|a\d+oi|o\d+ai)")


def gate_shape(short, x, y, w, h):
    """IEEE-style shapes for the plain families, a labelled box for the compound ones."""
    fam = re.sub(r"_\d+$", "", short)
    base = re.sub(r"\d.*$", "", fam)
    if fam.startswith("inv"):
        return f'<path d="M{x} {y}L{x + w - 8} {y + h / 2}L{x} {y + h}Z"/>'
    if base in ("and", "nand"):
        r = h / 2
        return f'<path d="M{x} {y}H{x + w - 8 - r}A{r} {r} 0 0 1 {x + w - 8 - r} {y + h}H{x}Z"/>'
    if base in ("or", "nor"):
        return (f'<path d="M{x} {y}Q{x + w * 0.55} {y} {x + w - 8} {y + h / 2}Q{x + w * 0.55} {y + h} {x} {y + h}'
                f'Q{x + w * 0.22} {y + h / 2} {x} {y}Z"/>')
    if fam.startswith("df"):
        return f'<rect x="{x}" y="{y}" width="{w - 8}" height="{h}" rx="3"/><path class="lz-clk" d="M{x} {y + h - 14}l8 6l-8 6"/>'
    return f'<rect x="{x}" y="{y}" width="{w - 8}" height="{h}" rx="6"/>'


def gates_svg(L):
    G, C = L["gates"], L["cells"]
    cells = {c["id"]: c for c in G["cells"]}
    maxl = max(c["level"] for c in G["cells"])
    colw, gw, top = 128, 72, 30
    cols = {}
    for c in G["cells"]:
        cols.setdefault(c["level"], []).append(c["id"])
    drv = {(d, p): s for s, d, p in G["edges"]}
    pins_of = lambda cid: sorted(p for p, d in C[cells[cid]["cell"]]["pins"].items()
                                 if d == "input" and p not in ("VPWR", "VGND", "VPB", "VNB", "CLK", "RESET_B", "SET_B"))
    # order: flops by register, then each column by where its consumers sit
    y = {}
    reg_order = [r["inst"] for r in G["regs"]]
    gap = 14

    def height(cid):
        return max(30, 14 * len(pins_of(cid)) + 8)
    succ = {}
    for s, d, p in G["edges"]:
        succ.setdefault(s, []).append(d)
    for lev in range(0, maxl + 1):
        ids = cols.get(lev, [])
        if lev == 0:
            ids = reg_order
        else:
            ids.sort(key=lambda i: sum(y.get(d, 0) for d in succ.get(i, [])) / max(1, len(succ.get(i, []))))
        cur = top
        for i in ids:
            y[i] = cur
            cur += height(i) + gap
    xin = 18
    x = lambda lev: 190 + (maxl - lev) * colw
    ins = G["inputs"]
    # boundary inputs, left, in the order of their first consumer
    ins = sorted(ins, key=lambda b: min((y[d] for s, d, p in G["edges"] if s == b["id"]), default=0))
    yi, cur = {}, top
    for b in ins:
        yi[b["id"]] = cur; cur += 30
    W = x(0) + gw + 120
    Hh = max(max(y[i] + height(i) for i in y), cur) + 40
    o = [f'<svg viewBox="0 0 {W} {Hh}" width="{W}" height="{Hh}" class="lz-gates" role="group" aria-label="The sequencer\'s gates, from the hardened netlist">']

    def pin_y(cid, p):
        ps = pins_of(cid)
        return y[cid] + 4 + (ps.index(p) + 1) * (height(cid) - 8) / (len(ps) + 1)

    def out_xy(src):
        if src in cells:
            return x(cells[src]["level"]) + gw, y[src] + height(src) / 2
        return xin + 150, yi[src] + 9
    # wires first
    for s, d, p in G["edges"]:
        sx, sy = out_xy(s)
        dx, dy = x(cells[d]["level"]), pin_y(d, p)
        if s in cells and cells[s]["level"] <= cells[d]["level"]:   # feedback from a flop: around the top
            o.append(f'<path class="lz-w lz-fb" data-src="{s}" d="M{sx} {sy}H{sx + 10}V{8}H{dx - 12}V{dy}H{dx}"/>')
        else:
            mx = dx - 10 - (sum(map(ord, s)) % 5) * 3
            o.append(f'<path class="lz-w" data-src="{s}" d="M{sx} {sy}H{mx}V{dy}H{dx}"/>')
    for b in ins:
        lab = clean(b["net"]) if b["kind"] == "flop" else ("outside logic" if b["kind"] == "more" else clean(b["net"]))
        o.append(f'<g class="lz-in" id="lz-g-{b["id"]}" data-node="{b["id"]}"><rect x="{xin}" y="{yi[b["id"]]}" width="150" height="18" rx="9"/>'
                 f'<text x="{xin + 8}" y="{yi[b["id"]] + 13}">{esc(lab)}</text>'
                 f'<text class="lz-v" x="{xin + 142}" y="{yi[b["id"]] + 13}" text-anchor="end" data-v="{b["id"]}">X</text></g>')
    for cid, c in cells.items():
        gx, gy, gh = x(c["level"]), y[cid], height(cid)
        inv = bool(INV_OUT.match(c["short"]))
        bub = f'<circle class="lz-bub" cx="{gx + gw - 4}" cy="{gy + gh / 2}" r="4"/>' if inv else ""
        nb = "".join(f'<circle class="lz-bub" cx="{gx - 4}" cy="{pin_y(cid, p)}" r="3.5"/>'
                     for p in pins_of(cid) if p.endswith("_N"))
        lab = c["reg"] or c["short"]
        o.append(f'<g class="lz-gate{" lz-ff" if c["ff"] else ""}" id="lz-g-{cid}" data-node="{cid}" data-cell="{esc(c["cell"])}" '
                 f'tabindex="0" role="button" aria-label="{esc(c["short"])} {esc(cid)}{" register " + esc(c["reg"]) if c["reg"] else ""}">'
                 + gate_shape(c["short"], gx, gy, gw, gh) + bub + nb
                 + f'<text x="{gx + (gw - 8) / 2}" y="{gy + gh + 11}" class="lz-gl">{esc(lab)}</text>'
                 + f'<text class="lz-v" x="{gx + gw + 4}" y="{gy + gh / 2 - 5}" data-v="{cid}">X</text></g>')
    o.append(f'<text x="18" y="{Hh - 12}" class="lz-cap">{len(cells)} gates from {esc(L["sources"]["netlist"]["file"])}; '
             f'{G["buffers_walked"]} buffers the flow inserted are walked through, not drawn; clock and reset are not drawn.</text>')
    return "".join(o) + "</svg>"


# ----------------------------------------------------------------------------------------------- one cell
def ladder_svg(cell, c):
    """The cell's transistors on net rails: VPWR on top, VGND at the bottom, every other net between."""
    fets = c["fets"]
    nets = []
    for f in fets:
        for n in (f["d"], f["s"]):
            if n not in nets and n not in ("VPWR", "VGND"):
                nets.append(n)
    outs = [p for p, d in c["pins"].items() if d == "output"]
    ptouch = lambda n: any(f["type"] == "p" and n in (f["d"], f["s"]) for f in fets)
    ntouch = lambda n: any(f["type"] == "n" and n in (f["d"], f["s"]) for f in fets)
    nets.sort(key=lambda n: (0 if ptouch(n) and not ntouch(n) else 1 if ptouch(n) else 2, n not in outs, n))
    rails = ["VPWR"] + nets + ["VGND"]
    ry = {n: 24 + k * 34 for k, n in enumerate(rails)}
    dx = 56
    W = 70 + dx * len(fets)
    Hh = ry["VGND"] + 30
    o = [f'<svg viewBox="0 0 {W} {Hh}" width="{W}" height="{Hh}" class="lz-lad" role="img" aria-label="{esc(cell)}: {len(fets)} transistors on their nets">']
    for n in rails:
        o.append(f'<path class="lz-rail{" lz-pwr" if n in ("VPWR", "VGND") else ""}" d="M60 {ry[n]}H{W - 8}"/>'
                 f'<text x="4" y="{ry[n] + 4}" class="lz-rn{" lz-out" if n in outs else ""}">{esc(n if not n.startswith("a_") else "·" + n[2:].split("#")[0])}</text>')
    for k, f in enumerate(sorted(fets, key=lambda f: (f["type"] != "p", f["g"], f["name"]))):
        xx = 76 + k * dx
        y0, y1 = sorted((ry[f["d"]], ry[f["s"]]))
        mid = (y0 + y1) / 2
        bub = f'<circle cx="{xx - 9}" cy="{mid}" r="3" class="lz-pb"/>' if f["type"] == "p" else ""
        o.append(f'<g class="lz-fet lz-{f["type"]}" data-gate="{esc(f["g"])}">'
                 f'<path d="M{xx} {y0}V{mid - 10}M{xx} {mid + 10}V{y1}M{xx - 4} {mid - 10}V{mid + 10}M{xx} {mid - 10}H{xx - 4}M{xx} {mid + 10}H{xx - 4}'
                 f'M{xx - 7} {mid - 9}V{mid + 9}M{xx - 7} {mid}H{xx - 16}"/>{bub}'
                 f'<text x="{xx - 18}" y="{mid + 4}" text-anchor="end">{esc(f["g"] if not f["g"].startswith("a_") else "·" + f["g"][2:].split("#")[0])}</text>'
                 f'<title>{esc(f["name"])}: {"PMOS" if f["type"] == "p" else "NMOS"}, W {f["w"]} µm, L {f["l"]} µm, gate {esc(f["g"])}</title></g>')
    return "".join(o) + "</svg>"


LAYER_ORDER = ["nwell", "diff", "tap", "poly", "li1", "licon", "met1", "mcon"]


def layout_svg(cell, c):
    rs = c["layout"]
    if not rs:
        return ""
    x0 = min(r[1] for r in rs); y0 = min(r[2] for r in rs); x1 = max(r[3] for r in rs); y1 = max(r[4] for r in rs)
    s = 220 / max(y1 - y0, 0.1)
    W, Hh = (x1 - x0) * s, (y1 - y0) * s
    o = [f'<svg viewBox="0 0 {W:.1f} {Hh:.1f}" class="lz-lay" role="img" aria-label="{esc(cell)} layout from the PDK GDS, '
         f'{x1 - x0:.2f} by {y1 - y0:.2f} µm">']
    for layer in LAYER_ORDER:
        for r in rs:
            if r[0] == layer:
                o.append(f'<rect class="lz-L-{layer}" x="{(r[1] - x0) * s:.1f}" y="{(y1 - r[4]) * s:.1f}" '
                         f'width="{(r[3] - r[1]) * s:.1f}" height="{(r[4] - r[2]) * s:.1f}"/>')
    # the channels: where poly crosses diffusion, which is what a planar MOSFET is
    for p in channels(rs):
        o.append(f'<rect class="lz-ch" x="{(p[0] - x0) * s:.1f}" y="{(y1 - p[3]) * s:.1f}" '
                 f'width="{(p[2] - p[0]) * s:.1f}" height="{(p[3] - p[1]) * s:.1f}"/>')
    return "".join(o) + "</svg>"


def channels(rs):
    """Poly-over-diffusion overlaps, merged where they touch: the transistor channels of a planar cell."""
    diff = [r for r in rs if r[0] == "diff"]
    poly = [r for r in rs if r[0] == "poly"]
    out = []
    for p in poly:
        for d in diff:
            a = (max(p[1], d[1]), max(p[2], d[2]), min(p[3], d[3]), min(p[4], d[4]))
            if a[0] < a[2] and a[1] < a[3]:
                out.append(a)
    out = sorted(set(out))
    merged = []
    for a in out:
        for k, m in enumerate(merged):
            if a[0] <= m[2] and m[0] <= a[2] and a[1] <= m[3] and m[1] <= a[3]:
                merged[k] = (min(a[0], m[0]), min(a[1], m[1]), max(a[2], m[2]), max(a[3], m[3])); break
        else:
            merged.append(a)
    return merged


def cell_templates(L):
    out = []
    for cell, c in sorted(L["cells"].items()):
        fets = c["fets"]
        rows = "".join(f'<tr data-gate="{esc(f["g"])}"><td>{esc(f["name"])}</td><td>{"PMOS" if f["type"] == "p" else "NMOS"}</td>'
                       f'<td class="num">{f["w"]}</td><td class="num">{f["l"]}</td><td><code>{esc(f["g"])}</code></td>'
                       f'<td><code>{esc(f["d"])}</code></td><td><code>{esc(f["s"])}</code></td></tr>' for f in fets)
        func = "; ".join(f"{p} = {f}" for p, f in c["func"].items())
        short = cell.replace("sky130_fd_sc_hd__", "")
        out.append(
            f'<template id="lz-t-{esc(short)}"><h4>{esc(short)} <span class="muted">({esc(cell)})</span></h4>'
            f'<p class="small">{"A flip-flop: Q takes D on the rising clock edge; reset clears it" if c["ff"] else "Function, from the PDK Liberty file: <code>" + esc(func) + "</code>"}. '
            f'{len(fets)} transistors ({sum(f["type"] == "p" for f in fets)} PMOS, {sum(f["type"] == "n" for f in fets)} NMOS) from the PDK SPICE netlist.</p>'
            f'<div class="lz-cellviews"><figure><figcaption>Transistors on their nets</figcaption><div class="lz-scroll">{ladder_svg(cell, c)}</div></figure>'
            f'<figure><figcaption>Layout, from the PDK GDS: {len(channels(c["layout"]))} outlined channels, where poly crosses diffusion</figcaption>{layout_svg(cell, c)}'
            f'<p class="lz-key">{"".join(f"<span class=lz-L-{l}></span>{l}" for l in LAYER_ORDER)}</p></figure></div>'
            f'<details><summary>The {len(fets)} transistors</summary><div class="tablewrap"><table><thead><tr><th>Name</th><th>Type</th>'
            f'<th class="num">W µm</th><th class="num">L µm</th><th>Gate</th><th>Drain</th><th>Source</th></tr></thead><tbody>{rows}</tbody></table></div></details>'
            f'</template>')
    return "".join(out)


# ------------------------------------------------------------------------------------------------- the tab
def die_net(c):
    """The gate's output net as the layout (DEF) names it: the netlist's escaped name without its backslash."""
    n = next(iter(c["out"].values()), "")
    return n.lstrip("\\").strip()


def section():
    L = load()
    if not L:
        return '<p class="callout warn">The lens data (<code>docs/atlas/lens.json</code>) is not in this build of the page.</p>'
    F, G = L["fsm"], L["gates"]
    model = {"states": F["states"], "edges": F["edges"], "reset": F["reset"],
             "regs": G["regs"], "inputs": [{"id": b["id"], "kind": b["kind"], "net": clean(b["net"])} for b in G["inputs"]],
             "gates": [{"id": c["id"], "cell": c["cell"], "short": c["short"], "ff": c["ff"], "func": c["func"], "reg": c["reg"],
                        "level": c["level"], "net": die_net(c)} for c in G["cells"]],
             "edges_g": G["edges"],
             "pins": {t: [p for p, d in c["pins"].items() if d == "input"] for t, c in L["cells"].items()}}
    src = L["sources"]
    return (
        '<p>One small piece of the tile, the <b>cost-evaluation sequencer</b>, seen four ways. Its three registers '
        '(<code>eval_busy</code>, <code>idx</code>, <code>phase</code>) walk the shared cost engine over the five engine rows, two cycles each. '
        'Pick a state, a highlighted RTL line or a gate: the other views follow. Every view is read from a file: the state machine '
        'from simulating the RTL, the gates from the hardened netlist, the transistors and layout from the SkyWater PDK.</p>'
        '<div class="lz-ctl"><button type="button" class="lz-step" data-step="-1">Previous state</button>'
        '<button type="button" class="lz-play" aria-pressed="false">Play the sweep</button>'
        '<button type="button" class="lz-step" data-step="1">Next state</button>'
        '<label class="lz-start"><input type="checkbox" id="lz-start" checked> A descriptor is waiting (f_valid 1, c_valid 0)</label></div>'
        '<p class="lz-now" aria-live="polite"></p>'
        f'<figure class="lz-pane lz-p-fsm"><figcaption><b>1 · State machine</b> the viewing points</figcaption><div class="lz-scroll">{fsm_svg(L)}</div></figure>'
                f'<figure class="lz-pane lz-p-rtl"><figcaption><b>2 · RTL</b> <code>{esc(L["rtl"]["file"])}</code></figcaption>{rtl_html(L)}</figure>'
        f'<figure class="lz-pane lz-p-gates"><figcaption><b>3 · Gates</b> values for the selected state; X where they depend on logic outside the view</figcaption>'
        f'<div class="lz-scroll">{gates_svg(L)}</div></figure>'
        '<figure class="lz-pane lz-p-cell"><figcaption><b>4 · Transistors and layout</b> of the selected gate</figcaption><div id="lz-cell"></div></figure>'
        '<details class="lz-fin"><summary>And on a FinFET process? (a concept, not this chip)</summary>'
        '<p>SKY130 is a planar process: each transistor above is a flat channel where a poly line crosses diffusion. Processes from about '
        '22 nm down wrap the gate around a thin vertical fin, so one transistor is one or more fins and its width comes in whole fins. '
        'The logic, the gates and the state machine would be the same; only this last view would change. No FinFET layout of this design '
        'exists, so none is drawn.</p></details>'
        f'<p class="small muted">Sources: {esc(src["rtl"]["file"])} ({src["rtl"]["sha256"]}), {esc(src["netlist"]["file"])} '
        f'({src["netlist"]["sha256"]}), PDK {esc(pathlib.Path(src["spice"]["file"]).name)} ({src["spice"]["sha256"]}) and '
        f'{esc(pathlib.Path(src["gds"]["file"]).name)} ({src["gds"]["sha256"]}). Checked by <code>python3 -m pytest tools/test_atlas_lens.py</code>: '
        'the gates compute the state machine, every cell\'s transistors compute its gate, and every recording follows the state machine.</p>'
        + cell_templates(L)
        + f'<script type="application/json" id="lz-model">{json.dumps(model, separators=(",", ":")).replace("</", "<\\/")}</script>')


CSS = r"""
.lz-ctl{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:var(--sp-3) 0}
.lz-ctl button{font:inherit;padding:7px 14px;border-radius:999px;border:1px solid var(--line);background:var(--surface);color:var(--ink);cursor:pointer}
.lz-ctl button[aria-pressed="true"]{background:var(--control);color:var(--on_accent,var(--bg));border-color:var(--control)}
.lz-start{display:flex;gap:6px;align-items:center;color:var(--ink2);font-size:var(--fs-1)}
.lz-now{min-height:1.5em;font-weight:600;color:var(--ink)}
.lz-pane{margin:var(--sp-3) 0;background:var(--surface);border:1px solid var(--line);border-radius:14px;padding:12px}
.lz-pane figcaption{font-size:var(--fs-1);color:var(--ink2);margin-bottom:8px}.lz-pane figcaption b{color:var(--ink)}
.lz-grid{display:grid;grid-template-columns:minmax(0,5fr) minmax(0,7fr);gap:var(--sp-3)}
@media (max-width:980px){.lz-grid{grid-template-columns:minmax(0,1fr)}}
.lz-scroll{overflow-x:auto}
.lz-fsm{width:100%;min-width:760px;height:auto;display:block}
.lz-gates{display:block;max-width:none;height:auto}
.lz-state rect{fill:var(--bg);stroke:var(--line);stroke-width:1.5;transition:fill .2s,stroke .2s}
.lz-state{cursor:pointer}.lz-state:focus{outline:none}.lz-state:focus-visible rect{stroke:var(--signal);stroke-width:3}
.lz-state.on rect{fill:var(--control);stroke:var(--control)}.lz-state.on text{fill:var(--on_accent,var(--bg))}
.lz-sn{font:600 13px var(--sans,system-ui);fill:var(--ink);text-anchor:middle}.lz-ss{font:11px var(--mono);fill:var(--ink2);text-anchor:middle}
.lz-edge{fill:none;stroke:var(--line);stroke-width:1.6;transition:stroke .2s}.lz-ahp{fill:var(--line)}
.lz-edge.on{stroke:var(--control);stroke-width:2.6}
.lz-cap{font:11px var(--sans,system-ui);fill:var(--ink2)}
.lz-rtl{font:12.5px/1.55 var(--mono);overflow-x:auto;max-height:360px;overflow-y:auto;border-radius:8px;background:var(--bg);padding:6px 0}
.lz-l{display:flex;gap:10px;padding:0 10px;white-space:pre}.lz-l code{background:none;padding:0;font:inherit;color:var(--ink2)}
.lz-ln{color:var(--dim,var(--ink2));opacity:.6;min-width:3ch;text-align:right;user-select:none}
.lz-br{cursor:pointer}.lz-br code{color:var(--ink)}.lz-br:hover{background:var(--surface)}
.lz-l.on{background:color-mix(in srgb,var(--control) 22%,transparent);box-shadow:inset 3px 0 var(--control)}
.lz-reg{color:var(--control);font-weight:600}
.lz-w{fill:none;stroke:var(--line);stroke-width:1.2}.lz-w.v1{stroke:var(--control);stroke-width:1.8}.lz-w.v0{stroke:var(--signal);opacity:.75}
.lz-fb{stroke-dasharray:4 3}
.lz-gate path,.lz-gate rect{fill:var(--bg);stroke:var(--ink2);stroke-width:1.3}.lz-gate{cursor:pointer}
.lz-gate.lz-ff rect{stroke:var(--control);stroke-width:2}.lz-clk{fill:none}
.lz-gate.on path,.lz-gate.on rect{stroke:var(--signal);stroke-width:2.6}
.lz-gate:focus{outline:none}.lz-gate:focus-visible path,.lz-gate:focus-visible rect{stroke:var(--signal);stroke-width:3}
.lz-bub{fill:var(--bg);stroke:var(--ink2);stroke-width:1.2}
.lz-gl{font:10.5px var(--mono);fill:var(--ink2);text-anchor:middle}.lz-ff .lz-gl{fill:var(--control);font-weight:600}
.lz-v{font:600 11px var(--mono);fill:var(--dim,var(--ink2))}.lz-v.v1{fill:var(--control)}.lz-v.v0{fill:var(--signal)}
.lz-in rect{fill:var(--bg);stroke:var(--line)}.lz-in text{font:11px var(--mono);fill:var(--ink2)}
.lz-cellviews{display:grid;grid-template-columns:minmax(0,3fr) minmax(0,2fr);gap:var(--sp-3);align-items:start}
@media (max-width:860px){.lz-cellviews{grid-template-columns:minmax(0,1fr)}}
.lz-cellviews figure{margin:0}.lz-cellviews figcaption{font-size:var(--fs-1);color:var(--ink2);margin-bottom:6px}
.lz-lad{display:block;max-width:none;height:auto}
.lz-rail{stroke:var(--line);stroke-width:1.2}.lz-rail.lz-pwr{stroke:var(--ink2);stroke-width:2}
.lz-rn{font:11px var(--mono);fill:var(--ink2)}.lz-rn.lz-out{fill:var(--control);font-weight:600}
.lz-fet path{fill:none;stroke:var(--ink);stroke-width:1.5}.lz-fet text{font:10.5px var(--mono);fill:var(--ink2)}
.lz-p path{stroke:var(--compute)}.lz-n path{stroke:var(--memory)}.lz-pb{fill:var(--bg);stroke:var(--compute);stroke-width:1.2}
.lz-fet.on path{stroke-width:3}.lz-fet.on text{fill:var(--ink);font-weight:700}
.lz-lay{width:auto;max-width:100%;height:220px;display:block;background:#07080b;border-radius:8px}
.lz-L-nwell{fill:#1b2a3a}.lz-L-diff{fill:#3a9d5d;opacity:.85}.lz-L-tap{fill:#2a7a4a;opacity:.85}.lz-L-poly{fill:#d2493f;opacity:.8}
.lz-L-li1{fill:#8e7fe8;opacity:.28}.lz-L-licon{fill:#e9e3d3;opacity:.85}.lz-L-met1{fill:none;stroke:#4a78e0;stroke-width:1.2;opacity:.7}.lz-L-mcon{fill:#d9d4c8;opacity:.6}
.lz-lay .lz-L-poly{opacity:.95}.lz-ch{fill:none;stroke:#fff4cf;stroke-width:1.6}.lz-lay .lz-L-diff{opacity:.95}
.lz-key .lz-L-nwell{background:#1b2a3a}.lz-key .lz-L-diff{background:#3a9d5d}.lz-key .lz-L-tap{background:#2a7a4a}.lz-key .lz-L-poly{background:#d2493f}.lz-key .lz-L-li1{background:#8e7fe8}.lz-key .lz-L-licon{background:#e9e3d3}.lz-key .lz-L-met1{background:#4a78e0}.lz-key .lz-L-mcon{background:#d9d4c8}
.lz-key{display:flex;flex-wrap:wrap;gap:4px 12px;font-size:var(--fs-1);color:var(--ink2);margin:6px 0 0}
.lz-key span{display:inline-block;width:12px;height:12px;border-radius:3px;margin-right:4px;vertical-align:-2px}
.lz-cell tr.on{background:color-mix(in srgb,var(--control) 18%,transparent)}
.lz-fin{margin-top:var(--sp-3)}
.lz-die{font:inherit;font-size:var(--fs-1);margin-left:4px;padding:4px 10px;border-radius:999px;border:1px solid var(--control);background:none;color:var(--ink);cursor:pointer}
@media (prefers-reduced-motion:reduce){.lz-state rect,.lz-edge{transition:none}}
"""

JS = r"""
(()=>{
const M=document.getElementById('lz-model');if(!M)return;const D=JSON.parse(M.textContent);
const $=s=>document.querySelector(s),$$=s=>[...document.querySelectorAll(s)];
const RM=matchMedia('(prefers-reduced-motion: reduce)').matches;
const S={};D.states.forEach(s=>S[s.id]=s);
// a Liberty function in three-valued logic: 0, 1 or null (X)
const fn={};const compile=src=>{const t=src.match(/[A-Za-z_][A-Za-z0-9_]*|[()!&|^]/g);let i=0;
  const pk=()=>t[i],tk=()=>t[i++];
  const OR=()=>{let a=XOR();while(pk()==='|'){tk();const b=XOR(),x=a;a=v=>{const p=x(v),q=b(v);return p===1||q===1?1:(p===0&&q===0?0:null)}}return a};
  const XOR=()=>{let a=AND();while(pk()==='^'){tk();const b=AND(),x=a;a=v=>{const p=x(v),q=b(v);return p==null||q==null?null:p^q}}return a};
  const AND=()=>{let a=UN();while(pk()&&(pk()==='&'||pk()==='('||pk()==='!'||/^[A-Za-z_]/.test(pk()))){if(pk()==='&')tk();const b=UN(),x=a;
    a=v=>{const p=x(v),q=b(v);return p===0||q===0?0:(p===1&&q===1?1:null)}}return a};
  const UN=()=>{if(pk()==='!'){tk();const a=UN();return v=>{const p=a(v);return p==null?null:1-p}}
    if(pk()==='('){tk();const a=OR();tk();return a}const k=tk();return v=>v[k]===undefined?null:v[k]};return OR()};
const G={};D.gates.forEach(g=>G[g.id]=g);const drv={};D.edges_g.forEach(([s,d,p])=>drv[d+'.'+p]=s);
function values(st){
  const val={},bits={eval_busy:st.eval_busy,phase:st.phase,'idx[0]':st.idx&1,'idx[1]':st.idx>>1&1,'idx[2]':st.idx>>2&1};
  D.regs.forEach(r=>val[r.inst]=bits[r.bit]);
  const start=$('#lz-start')&&$('#lz-start').checked;
  D.inputs.forEach(b=>val[b.id]=(st.eval_busy===0&&b.kind==='flop'&&/(^|\.)f_valid$/.test(b.net))?(start?1:0):
    (st.eval_busy===0&&b.kind==='flop'&&/^c_valid$/.test(b.net)&&start)?0:null);
  const get=n=>{if(n in val)return val[n];const g=G[n];const o=Object.keys(g.func)[0];const f=fn[g.cell]||(fn[g.cell]=compile(g.func[o]));
    const a={};(D.pins[g.cell]||[]).forEach(p=>{const s=drv[n+'.'+p];if(s!==undefined)a[p]=get(s)});return val[n]=f(a)};
  D.gates.forEach(g=>{if(!g.ff)get(g.id)});
  const nxt={};D.regs.forEach(r=>nxt[r.bit]=get(drv[r.inst+'.D']));return [val,nxt]}
let cur=D.reset,timer=null;
const out=(s)=>{const st=S[s];const e=D.edges.filter(e=>e.from===s);const start=$('#lz-start').checked;
  const fv=start?4:0;return e.find(e=>e.inputs.includes(fv))||e[0]};
function show(s,why){cur=s;const st=S[s];
  $$('.lz-state').forEach(n=>n.classList.toggle('on',n.dataset.state===s));
  const e=out(s);$$('.lz-edge').forEach(n=>n.classList.toggle('on',+n.dataset.edge===D.edges.indexOf(e)));
  $$('.lz-l').forEach(n=>n.classList.toggle('on',+n.dataset.line===e.line));
  const l=document.getElementById('lz-l'+e.line);if(l&&why!=='rtl'){const box=l.parentNode;const t=l.offsetTop-box.offsetTop-box.clientHeight/2;box.scrollTo({top:t,behavior:RM?'auto':'smooth'})}
  const [val,nxt]=values(st);
  $$('.lz-v').forEach(n=>{const v=val[n.dataset.v];n.textContent=v==null?'X':v;n.classList.toggle('v1',v===1);n.classList.toggle('v0',v===0)});
  $$('.lz-w').forEach(n=>{const v=val[n.dataset.src];n.classList.toggle('v1',v===1);n.classList.toggle('v0',v===0)});
  const to=S[e.to];const nx=`${nxt.eval_busy==null?'X':nxt.eval_busy}/${[nxt['idx[2]'],nxt['idx[1]'],nxt['idx[0]']].map(v=>v==null?'X':v).join('')}/${nxt.phase==null?'X':nxt.phase}`;
  $('.lz-now').textContent=`${st.name}: line ${e.line} runs, next ${to.name}. The gates compute eval_busy/idx/phase = ${nx} for the next clock.`}
function cell(id){const g=G[id];if(!g)return;$$('.lz-gate').forEach(n=>n.classList.toggle('on',n.dataset.node===id));
  const t=document.getElementById('lz-t-'+g.short);const box=$('#lz-cell');box.innerHTML='';if(t)box.appendChild(t.content.cloneNode(true));
  const p=document.createElement('p');p.className='small';p.textContent=`Gate ${id} in the netlist${g.reg?', the flip-flop that holds '+g.reg:''}. Hover a transistor, or a row of the table, to see which input drives it.`;
  if(g.net&&document.getElementById('ex-find')){const b=document.createElement('button');b.type='button';b.className='lz-die';b.textContent=`Find its output wire, ${g.net}, on the real die`;
    b.addEventListener('click',()=>{location.hash='#layout';let n=0;const t=setInterval(()=>{const f=document.getElementById('ex-find'),l=document.getElementById('ex-nets');
      if(f&&l&&l.children.length){clearInterval(t);f.value=g.net;f.dispatchEvent(new Event('change'));f.scrollIntoView({block:'center',behavior:RM?'auto':'smooth'})}else if(++n>80)clearInterval(t)},100)});
    p.append(' ',b)}
  box.prepend(p);
  box.querySelectorAll('[data-gate]').forEach(n=>n.addEventListener('pointerenter',()=>{const k=n.dataset.gate;box.querySelectorAll('[data-gate]').forEach(m=>m.classList.toggle('on',m.dataset.gate===k))}))}
const order=D.states.map(s=>s.id);
const step=d=>{if(d>0)show(out(cur).to);else{const prev=D.edges.find(e=>e.to===cur&&e.from!==cur);show(prev?prev.from:cur)}};
$$('.lz-state').forEach(n=>{n.addEventListener('click',()=>show(n.dataset.state));n.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();show(n.dataset.state)}})});
$$('.lz-br').forEach(n=>{const go=()=>{const e=D.edges.find(e=>e.line===+n.dataset.line);if(e)show(e.from,'rtl')};n.addEventListener('click',go);n.addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();go()}})});
$$('.lz-gate').forEach(n=>{n.addEventListener('click',()=>cell(n.dataset.node));n.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();cell(n.dataset.node)}})});
$$('.lz-step').forEach(b=>b.addEventListener('click',()=>step(+b.dataset.step)));
$('#lz-start').addEventListener('change',()=>show(cur));
const play=$('.lz-play');play.addEventListener('click',()=>{const on=play.getAttribute('aria-pressed')!=='true';play.setAttribute('aria-pressed',on);play.textContent=on?'Pause':'Play the sweep';
  clearInterval(timer);if(on)timer=setInterval(()=>step(1),RM?1600:900)});
const io=new IntersectionObserver(es=>{if(!es[0].isIntersecting&&timer){clearInterval(timer);timer=null;play.setAttribute('aria-pressed','false');play.textContent='Play the sweep'}});io.observe($('.lz-p-fsm'));
show(D.reset);cell(D.regs[0].inst);
})();
"""
