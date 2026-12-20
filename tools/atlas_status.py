"""Design-review status boards for the Tiny Tapeout, Boards and Manufacturing tabs.

Each board opens its tab the way a design review opens a section: one status
line with its evidence level, the figures that decide it, and what is still
open. Every figure is read from docs/tapeout/facts.json, docs/timing.json and
docs/metrics.json; open items are derived from those figures (a warning count
above zero is an open item) or quoted from the evidence table's pending list.
Nothing here is typed in by hand.
"""
import html
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent


def esc(s):
    return html.escape(str(s), quote=True)


def _load(p):
    f = ROOT / p
    return json.loads(f.read_text()) if f.exists() else None


def _facts():
    f = _load("docs/tapeout/facts.json") or {"targets": {}}
    return {t: {x["name"]: x for x in v["facts"]} for t, v in f["targets"].items()}, f["targets"]


def _v(f, name):
    x = f.get(name)
    return None if x is None else x["value"]


def _first(s):
    s = s.strip()
    for sep in (". ", "; ", ": "):
        if sep in s[:220]:
            return s[: s.index(sep) + 1].rstrip(";:") + ("" if s[: s.index(sep) + 1].endswith(".") else ".")
    return s[:220]


def board(key, status, kind, kpis, opens, source):
    """kpis: [(label, value, unit, ok)] where ok is True, False or None; opens: [str]."""
    tiles = "".join(
        f'<div class="sb-k {"" if ok is None else ("ok" if ok else "warn")}"><span>{esc(lab)}</span>'
        f'<b data-to="{esc(val)}">{esc(val)}</b><i>{esc(unit)}</i></div>' for lab, val, unit, ok in kpis)
    items = "".join(f"<li>{esc(o)}</li>" for o in opens) or "<li>Nothing open in the records.</li>"
    return (f'<div class="sboard" id="sb-{key}" role="group" aria-label="Status">'
            f'<div class="sb-head"><span class="sb-chip k-{kind}">{esc(kind_label(kind))}</span><p>{esc(status)}</p></div>'
            f'<div class="sb-kpis">{tiles}</div>'
            f'<div class="sb-open"><h4>Open</h4><ul>{items}</ul></div>'
            f'<p class="sb-src">Read from {source}</p></div>')


def kind_label(k):
    return {"gl": "Tool output · gate level", "synth": "Tool output · synthesis", "plan": "Planned", "partial": "Tool output · one block"}[k]


def tile():
    F, T = _facts()
    tt = F.get("tt_tile", {})
    tm = (_load("docs/timing.json") or {"runs": [{}]})["runs"][-1]
    if not tt:
        return ""
    slew, cap, fan = _v(tt, "max slew violations, all corners"), _v(tt, "max capacitance violations, all corners"), _v(tt, "max fanout violations, all corners")
    clean = all(_v(tt, n) == 0 for n in ("Magic DRC", "route DRC", "LVS errors", "antenna violating nets"))
    status = (f'Tile {tm.get("version", "")}, {tm.get("label", "").split(",")[0]}: hardened at {tm.get("period_ns")} ns; DRC, LVS and antenna {"all 0" if clean else "NOT all 0"}; '
              f'gate-level tests {tm.get("gate_level_tests", "not recorded")}.')
    kpis = [("Die", f'{_v(tt, "die area")}', "mm²", None),
            ("Utilisation", f'{_v(tt, "core utilisation") * 100:.1f}', "%", None),
            ("Setup slack, worst", f'{_v(tt, "worst setup slack, all corners"):+.2f}', "ns", _v(tt, "worst setup slack, all corners") >= 0),
            ("Hold slack, worst", f'{_v(tt, "worst hold slack, all corners"):+.3f}', "ns", _v(tt, "worst hold slack, all corners") >= 0),
            ("f max, slow corner", f'{tm.get("fmax_slow_MHz", "")}', "MHz", None),
            ("Slew warnings", f"{slew:,}", "", slew == 0),
            ("Capacitance", f"{cap:,}", "", cap == 0),
            ("Fanout warnings", f"{fan:,}", "", fan == 0)]
    opens = []
    if slew:
        by = {k: v for k, v in (tm.get("slew_by_corner") or {}).items() if v}
        opens.append(f"{slew:,} max-slew warnings at the worst corner" + ("; by corner " + ", ".join(f"{k} {v}" for k, v in by.items()) if by else "") + ".")
    if fan:
        opens.append(f"{fan:,} max-fanout warnings across all corners.")
    if cap:
        opens.append(f"{cap:,} max-capacitance warnings.")
    return board("tile", status, "gl", kpis, opens,
                 "<code>docs/tapeout/facts.json</code> and <code>docs/timing.json</code>")


def boards(metrics):
    b = metrics.get("boards") or []
    if not b:
        return ""
    big = [x for x in b if x["luts"] > 2000]
    pend = [_first(p) for p in metrics.get("pending", []) if any(w in p for w in ("Never run on hardware", "Basys 3 bring-up", "board images"))]
    kpis = [("ECP5 images placed and routed", str(len(b)), "", None),
            ("Largest image", f'{max(x["luts"] for x in b):,}', "LUT", None),
            ("f max, HYDRA images", f'{min(x["fmax"] for x in big):.1f}–{max(x["fmax"] for x in big):.1f}' if big else "–", "MHz", None),
            ("Runs on a real board", "0", "", False)]
    return board("boards", f"{len(b)} ECP5 images have synthesis, place-and-route (nextpnr) and timing results; "
                           "the other plans are simulated only, and no image has run on a board yet.",
                 "synth", kpis, pend, "<code>docs/metrics.json</code>")


def mfg(metrics):
    F, T = _facts()
    of = F.get("openframe_core", {})
    if not of:
        return ""
    run = T["openframe_core"].get("run", "")
    pend = [_first(p) for p in metrics.get("pending", []) if any(w in p for w in ("never hardened", "boundary scan"))]
    slew, cap, fan = (_v(of, n) for n in ("max slew violations, all corners", "max capacitance violations, all corners", "max fanout violations, all corners"))
    if slew:
        pend.insert(0, f"Core block run {run.split('/')[-1]}: {slew:,} slew, {cap:,} capacitance and {fan:,} fanout warnings.")
    import atlas_schematic
    note = atlas_schematic.core_run_note()
    if note:
        pend.insert(0, "The laid-out core is not today's core. " + note)
    kpis = [("Core die", _v(of, "die area"), "mm²", None),
            ("Utilisation", f'{_v(of, "core utilisation") * 100:.1f}', "%", None),
            ("Setup slack, worst", f'{_v(of, "worst setup slack, all corners"):+.2f}', "ns", _v(of, "worst setup slack, all corners") >= 0),
            ("DRC / LVS", f'{_v(of, "Magic DRC")} / {_v(of, "LVS errors")}', "", _v(of, "Magic DRC") == 0 and _v(of, "LVS errors") == 0),
            ("Chip I/O", _v(of, "chip I/O (OpenFrame)"), "pads", None),
            ("Whole chip hardened", "no", "", False)]
    return board("mfg", f"{'An earlier' if note else 'The'} OpenFrame core block was placed and routed (run {run.rstrip('/').split('/')[-1]}); the whole chip, pads included, has not been.",
                 "partial", kpis, pend, "<code>docs/tapeout/facts.json</code> and <code>docs/metrics.json</code>")


CSS = r"""
.sboard{display:grid;grid-template-columns:minmax(0,1.6fr) minmax(0,1fr);grid-template-areas:"head head" "kpis open" "src src";gap:14px 22px;margin:var(--sp-3) 0 var(--sp-4);padding:18px 20px;border:1px solid var(--line);border-radius:14px;background:var(--raised);position:relative;overflow:hidden}
.sboard::before{content:"";position:absolute;inset:0 0 auto 0;height:3px;background:linear-gradient(90deg,var(--control),var(--signal),var(--compute));transform-origin:0 50%;transform:scaleX(var(--sb,1))}
.sb-head{grid-area:head;display:flex;flex-wrap:wrap;align-items:center;gap:10px 14px}.sb-head p{margin:0;font-weight:600}
.sb-chip{font:600 12px/1 var(--sans);padding:6px 10px;border-radius:999px;border:1px solid}
.sb-chip.k-gl{color:var(--ok);border-color:var(--ok);background:var(--memory-t)}.sb-chip.k-synth{color:var(--compute);border-color:var(--compute);background:var(--compute-t)}
.sb-chip.k-partial{color:var(--signal);border-color:var(--signal);background:var(--signal-t)}.sb-chip.k-plan{color:var(--control);border-color:var(--control);border-style:dashed}
.sboard>*{min-width:0}.sb-head p{overflow-wrap:anywhere}
.sb-kpis{grid-area:kpis;display:grid;grid-template-columns:repeat(auto-fill,minmax(min(140px,100%),1fr));gap:8px;align-content:start}
.sb-k{padding:10px 12px;border-radius:10px;background:var(--surface);border:1px solid var(--line);display:grid;grid-template-columns:1fr auto;align-items:baseline;gap:2px 6px}
.sb-k span{grid-column:1/-1;font-size:12px;color:var(--ink2)}.sb-k b{font-size:1.35rem;font-variant-numeric:tabular-nums;line-height:1.1}.sb-k i{font-style:normal;font-size:12px;color:var(--ink2)}
.sb-k.ok{border-color:var(--ok)}.sb-k.warn{border-color:var(--control);background:var(--control-t)}
.sb-open{grid-area:open}.sb-open h4{margin:0 0 6px;font-size:var(--fs-1);text-transform:uppercase;letter-spacing:.08em;color:var(--ink2)}
.sb-open ul{margin:0;padding-left:1.1em;display:grid;gap:6px;font-size:var(--fs-1)}
.sb-src{grid-area:src;margin:0;font-size:12px;color:var(--ink2)}
@media (max-width:820px){.sboard{grid-template-columns:1fr;grid-template-areas:"head" "kpis" "open" "src";padding:14px}}
@media (max-width:420px){.sb-kpis{grid-template-columns:1fr 1fr}.sb-k b{font-size:1.1rem}}
"""

JS = r"""
(()=>{
// status boards: when a tab is opened, the bar sweeps in and the figures count up (off under reduced motion)
const A=window.anime;if(!A||matchMedia('(prefers-reduced-motion: reduce)').matches)return;
const seen=new Set();
function play(sb){if(seen.has(sb)||!sb.getBoundingClientRect().height)return;seen.add(sb);
  A.animate(sb,{'--sb':[0,1],duration:900,ease:'outExpo'});
  A.animate(sb.querySelectorAll('.sb-k'),{opacity:[0,1],translateY:[12,0],duration:600,ease:'outExpo',delay:A.stagger(50,{start:100})});
  sb.querySelectorAll('.sb-k b').forEach(b=>{const t=b.textContent,m=t.match(/^([+-]?)([\d,]*\.?\d+)$/);if(!m)return;
    const v=parseFloat(m[2].replace(/,/g,'')),dp=(m[2].split('.')[1]||'').length,o={v:0};
    A.animate(o,{v,duration:1000,ease:'outExpo',delay:150,onUpdate:()=>{b.textContent=m[1]+o.v.toLocaleString('en-US',{minimumFractionDigits:dp,maximumFractionDigits:dp})},onComplete:()=>{b.textContent=t}})})}
const io=new IntersectionObserver(es=>es.forEach(e=>{if(e.isIntersecting)play(e.target)}),{threshold:.2});
document.querySelectorAll('.sboard').forEach(s=>io.observe(s));
addEventListener('hashchange',()=>setTimeout(()=>document.querySelectorAll('.sboard').forEach(s=>{const r=s.getBoundingClientRect();if(r.height&&r.top<innerHeight)play(s)}),80));
})();
"""
