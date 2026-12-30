"""
atlas_core.py -- the Manufacturing tab's "core block, as laid out" section.

Everything here is read from docs/tapeout/core_layout.json, which tools/render_core.py
writes from one layout run's DEF and metrics.json, and the picture is that tool's
docs/img/core-layout.png (copied to docs/site/media, like the tile's layout.png).
The section says what the run is and is not: the core block alone, not the chip,
and its electrical warnings stay listed as open.
"""
import html, json, pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA = ROOT / "docs/tapeout/core_layout.json"
IMG, MEDIA = ROOT / "docs/img/core-layout.png", ROOT / "docs/site/media/core-layout.png"
esc = html.escape


def fpga_images(*modules):
    """The FPGA plans whose file lists name any of these modules."""
    return sorted(f.stem for f in (ROOT / "plans").glob("*.yaml") if any(m in f.read_text() for m in modules))


def hollow(d):
    """The sentence for the TPU and vector unit when the layout holds only their control logic."""
    b = next((b for b in d["blocks"] if b["role"] == "cat6"), None)
    if not b or any(k.split(".")[-1] in ("u_array", "u_feeder", "u_lanes", "u_alu") and v > 50 for k, v in b.get("parts", {}).items()):
        return ""
    have = ", ".join(f"<code>{esc(k)}</code> ({v:,})" for k, v in b.get("parts", {}).items())
    imgs = ", ".join(f"<code>{esc(i)}</code>" for i in fpga_images("tpu_array", "simd_lanes"))
    return (f"<b>No TPU or vector arithmetic in this core.</b> Of the TPU (slot 2) and the vector unit (slot 1) only control, "
            f"drain and serial logic is in the layout, {b['cells']:,} cells in all: {have}. Synthesis removed the TPU's array and "
            f"feeders and the vector unit's lanes, so this core cannot run their jobs as built. Their arithmetic is in the FPGA "
            f"images {imgs} (built, never run on a board) and is tested in simulation (<code>make tpu</code>, <code>make simd</code>).")


def data():
    return json.loads(DATA.read_text()) if DATA.exists() else None


def stale():
    """Problems for the page's staleness check."""
    if not DATA.exists():
        return []
    if not IMG.exists() or not MEDIA.exists() or IMG.read_bytes() != MEDIA.read_bytes():
        return ["docs/site/media/core-layout.png is not docs/img/core-layout.png (copy it after render_core.py)"]
    return []


def corner(c):
    """max_ff_n40C_1v95 -> 'max · fast · −40 °C · 1.95 V'"""
    p = c.split("_")
    if len(p) != 4:
        return c
    speed = {"ff": "fast", "ss": "slow", "tt": "typical"}.get(p[1], p[1])
    temp = p[2].rstrip("C")
    temp = ("−" + temp[1:].lstrip("0")) if temp.startswith("n") else (temp.lstrip("0") or "0")
    return f"{p[0]} · {speed} · {temp} °C · {p[3][0]}.{p[3][2:]} V"


def chart(vals, kind, fmt):
    """One bar per corner, from zero; the worst one marked."""
    items = sorted(vals.items(), key=lambda kv: (kv[0].split("_")[1], kv[0].split("_")[0]))
    hi = max(max(v for _, v in items), 0.001)
    worst = min(vals, key=vals.get)
    W, X0, X1, RH = 420, 4, 330, 38
    H = 30 + RH * len(items)
    s = [f'<svg class="cr-ch" viewBox="0 0 {W} {H}" role="img" aria-label="{esc(kind)} slack at each of the {len(items)} '
         f'corners; the table below gives the same numbers">']
    s.append(f'<text class="cr-ax" x="{X0}" y="{H - 6}">0 ns</text>'
             f'<text class="cr-ax" x="{X1}" y="{H - 6}" text-anchor="middle">{fmt(hi)} ns</text>')
    for i, (c, v) in enumerate(items):
        y = 10 + i * RH
        w = max(1.5, (X1 - X0) * max(v, 0) / hi)
        cls = "cr-bar" + (" neg" if v < 0 else "") + (" worst" if c == worst else "")
        s.append(f'<text class="cr-lab" x="{X0}" y="{y + 10}">{esc(corner(c))}</text>'
                 f'<rect class="{cls}" x="{X0}" y="{y + 16}" width="{w:.1f}" height="14" rx="2"/>'
                 f'<text class="cr-val{" worst" if c == worst else ""}" x="{X0 + w + 6:.1f}" y="{y + 28}">{fmt(v)}'
                 f'{" worst" if c == worst else ""}</text>')
    return "".join(s) + "</svg>"


def section():
    d = data()
    if not d:
        return ""
    m = d["metrics"]
    hold, setup = d["hold_ws_ns"], d["setup_ws_ns"]
    worst_h, worst_s = min(hold.values()), min(setup.values())
    in_repo = d["run_dir"].startswith("~/src/hydra-skywater130")
    ok = lambda v: v == 0  # noqa: E731
    tiles = [("Magic DRC", m["magic__drc_error__count"], ok), ("Route DRC", m["route__drc_errors"], ok),
             ("LVS errors", m["design__lvs_error__count"], ok), ("XOR differences", m["design__xor_difference__count"], ok),
             ("Antenna nets", m["antenna__violating__nets"], ok),
             ("Worst setup slack", f"{worst_s:+.2f} ns", lambda _: worst_s >= 0),
             ("Worst hold slack", f"{worst_h:+.4f} ns", lambda _: worst_h >= 0)]
    warn = [("Slew warnings", m["design__max_slew_violation__count"]), ("Capacitance warnings", m["design__max_cap_violation__count"]),
            ("Fanout warnings", m["design__max_fanout_violation__count"])]
    tile_html = "".join(f'<div class="cr-t {"good" if f(v) else "bad"}"><span>{esc(k)}</span><b>{esc(f"{v:,}" if isinstance(v, int) else str(v))}</b>'
                        f'<small>{"clean" if f(v) else "fails"}</small></div>' for k, v, f in tiles)
    tile_html += '</div><h4 class="cr-h">Still open</h4><div class="cr-tiles w">' + "".join(f'<div class="cr-t open"><span>{esc(k)}</span><b>{v:,}</b><small>open</small></div>' for k, v in warn)
    blocks = "".join(f'<tr><td><span class="cr-sw" style="background:var(--{b["role"] if b["role"] != "dim" else "ink2"})"></span>'
                     f'{esc(b["label"])}</td><td class="num">{b["cells"]:,}</td><td class="num">{b["area_mm2"]:.3f}</td></tr>'
                     for b in d["blocks"])
    blocks += (f'<tr><td><span class="cr-sw" style="background:var(--memory)"></span>SRAM macros</td><td class="num">{d["macros"]}</td>'
               f'<td class="num">–</td></tr>')
    trows = "".join(f'<tr><td>{esc(corner(c))}</td><td class="num">{setup[c]:+.3f}</td><td class="num">{hold[c]:+.4f}</td></tr>'
                    for c in sorted(hold, key=lambda c: (c.split("_")[1], c.split("_")[0])))
    die = d["die_um"]
    alt = (f"Two views of the {die[0] / 1000:g} by {die[1] / 1000:g} mm core block from run {d['run']}. Left: its "
           f"{sum(b['cells'] for b in d['blocks']):,} logic cells coloured by RTL block, with the CPU and its caches filling the lower "
           f"two thirds around eight SRAM macros, the NTT and crypto blocks at the top among nine more, and the scheduler in the "
           f"middle on the left. Right: its {d['routed_total_um'] / 1e6:.1f} metres of signal wire, coloured by metal layer, "
           f"densest in the central channel.")
    return f"""
<section class="core5" id="core5" aria-labelledby="h-core5">
  <h3 id="h-core5">The five-slot core block, as laid out <small>run {esc(d['run'])}</small></h3>
  <p class="callout warn" role="note"><b>The core block only, not the chip, and not a tapeout sign-off.</b> This is one LibreLane run of
  <code>{esc(d['design'])}</code>, the hardened block that would sit inside the OpenFrame chip. The chip around it (padframe,
  pad multiplexer, connection to the harness) has not been laid out, and the run's slew, capacitance and fanout warnings are
  still open.{'' if in_repo else ' Its sources are in a working copy that is not yet committed to this repository.'}</p>
  {f'<p class="callout warn" role="note">{hollow(d)}</p>' if hollow(d) else ''}
  <h4 class="cr-h">Sign-off checks of this run</h4><div class="cr-tiles">{tile_html}</div>
  <figure class="cr-fig"><img src="media/core-layout.png" width="1200" height="{_img_h()}" loading="lazy" decoding="async" alt="{esc(alt)}">
    <figcaption>Drawn by <code>tools/render_core.py</code> from the run's DEF ({d['die_um'][0]:g} × {d['die_um'][1]:g} µm, SHA-256
    <code>{d['def_sha256'][:12]}</code>), each cell from its place and its library width; the summed wire length,
    {d['routed_total_um']:,} µm, agrees with the router's own {d['router_wirelength_um']:,} µm.</figcaption></figure>
  <div class="grid2">
    <div><h4>Setup slack at each corner</h4>{chart(setup, "Setup", lambda v: f"{v:+.2f}")}</div>
    <div><h4>Hold slack at each corner</h4>{chart(hold, "Hold", lambda v: f"{v:+.4f}")}</div>
  </div>
  <details><summary>The same slacks as a table</summary><div class="tablewrap"><table><thead><tr><th>Corner</th>
    <th class="num">Setup, ns</th><th class="num">Hold, ns</th></tr></thead><tbody>{trows}</tbody></table></div></details>
  <h4>What is in it</h4>
  <div class="tablewrap"><table class="nostack"><thead><tr><th>RTL block</th><th class="num">Logic cells</th><th class="num">Cell area, mm²</th></tr></thead>
  <tbody>{blocks}</tbody></table></div>
  <p class="cr-note">Fill, tap and decap cells are left out of the counts. "Top level" holds the cells the tools added outside any
  block: timing-repair buffers, antenna diodes and glue logic. Source: <code>docs/tapeout/core_layout.json</code>.</p>
</section>"""


def _img_h():
    try:
        from PIL import Image
        with Image.open(IMG) as im:
            return round(im.height * 1200 / im.width)
    except Exception:
        return 1140


CSS = """
.core5{margin-top:var(--sp-6)}.core5 h3 small{font-weight:500;color:var(--ink2);font-size:var(--fs-2);margin-left:.4em}
.cr-tiles{display:grid;gap:var(--sp-2);grid-template-columns:repeat(auto-fill,minmax(min(100%,140px),1fr));margin:var(--sp-2) 0 var(--sp-3)}.cr-h{margin:var(--sp-4) 0 0}
.cr-t{background:var(--surface);border-radius:var(--r-s);padding:var(--sp-2) var(--sp-3);border-top:3px solid var(--line)}
.cr-t span{display:block;font-size:var(--fs-1);color:var(--ink2)}.cr-t b{display:block;font-size:1.35rem;font-variant-numeric:tabular-nums}
.cr-t small{font-size:var(--fs-1);color:var(--ink2)}.cr-t.good{border-top-color:var(--ok)}.cr-t.bad{border-top-color:var(--danger)}
.cr-t.open{border-top-color:var(--control);background:var(--control-t)}
.cr-fig{margin:var(--sp-4) 0;background:var(--surface);border-radius:var(--r);padding:var(--sp-3)}
.cr-fig img{display:block;width:100%;height:auto;border-radius:var(--r-s)}.cr-fig figcaption{font-size:var(--fs-1);color:var(--ink2);margin-top:var(--sp-2)}
.cr-ch{display:block;width:100%;max-width:520px;height:auto;font-family:var(--sans)}.cr-ch text{fill:var(--ink2);font-size:13px}
.cr-ch .cr-lab{fill:var(--ink)}.cr-ch .cr-val.worst{fill:var(--ink);font-weight:700}.cr-zero{stroke:var(--ink2);stroke-width:1.5}
.cr-bar{fill:var(--ok);opacity:.75}.cr-bar.worst{opacity:1}.cr-bar.neg{fill:var(--danger)}
.cr-sw{display:inline-block;width:.8em;height:.8em;border-radius:2px;margin-right:.5em;vertical-align:-.05em}
.cr-note{font-size:var(--fs-1);color:var(--ink2)}
@media (max-width:599px){.cr-ch text{font-size:15px}.cr-tiles{grid-template-columns:1fr 1fr}}
"""
