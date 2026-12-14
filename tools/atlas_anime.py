"""The atlas page's anime.js layer: the scroll-scrubbed switch scene, the hero
title and the blueprint's wires.

The switch scene replays the two decisions of the recorded crossover trace
(tt/tile/test/test.py::test_roofline_crossover): a 4x4x4 INT8 multiply goes to
the vector unit, an 8x8x8 one to the systolic array. Every number, hex digit
and caption below is read from docs/atlas/traces/crossover.json; nothing is
typed. The SVG is written in its final state, so the page without scripting,
with reduced motion or printed still shows the second decision whole, and a
text version lists every step.

anime.js (MIT, tools/vendor/animejs) is inlined so the page stays one file; its
SHA-256 is checked here so a changed bundle cannot slip in unseen.
"""
import hashlib
import html
import json
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
VENDOR = HERE / "vendor/animejs/anime.umd.min.js"
ANIME_VERSION = "5.0.1"
ANIME_SHA256 = "4bf5c6f445d2199252d8e2a986d05f3612483485d02d7102fc7046ee70ccd811"

REFUSED = "cannot do this operation or data type"
NAMES = {"ENG_CPU": "CPU", "ENG_SIMD": "Vector unit", "ENG_TPU": "Systolic array", "ENG_NTT": "Butterflies",
         "ENG_CRYPTO": "Crypto slot"}
LOWER = {"ENG_CPU": "CPU", "ENG_SIMD": "vector unit", "ENG_TPU": "systolic array", "ENG_NTT": "butterflies",
         "ENG_CRYPTO": "crypto slot"}
ROLE = {"ENG_CPU": "signal", "ENG_SIMD": "memory", "ENG_TPU": "compute", "ENG_NTT": "control", "ENG_CRYPTO": "secure"}


def esc(s):
    return html.escape(str(s), quote=True)


def bundle():
    b = VENDOR.read_bytes()
    h = hashlib.sha256(b).hexdigest()
    if h != ANIME_SHA256:
        raise SystemExit(f"atlas_anime: {VENDOR} is not the vendored anime.js {ANIME_VERSION} (sha256 {h})")
    return b.decode("utf-8").replace("</script", "<\\/script")


def jobs(cx):
    """The two recorded decisions, each with its descriptor, costs, tag and calibration."""
    ev = cx["events"]
    sel = [e for e in ev if e["k"] == "select"]
    desc = [e for e in ev if e["k"] == "desc"]
    out = []
    for i in range(2):
        s, d = sel[i], desc[i]
        tag = next(e for e in ev if e["k"] == "tag" and e["c"] >= s["c"])
        cal = next(e for e in ev if e["k"] == "cal" and e["c"] > s["c"] and e["eng"] == s["eng"])
        ok = [r["cost"] for r in s["rows"] if r["why"] != REFUSED]
        mx = max(ok)
        out.append({
            "c": s["c"], "wd": d["wd"], "op": d["op"].replace("OPC_", ""), "dt": d["dtype"].replace("DT_", ""),
            "size": f"{d['m']}×{d['n']}×{d['kk']}", "m": d["m"], "n": d["n"],
            "win": s["eng"], "margin": s["margin"], "tag": tag["tag"],
            "meas": cal["meas"], "pred": cal["pred"], "k0": cal["k_cur"], "k1": cal["k_next"],
            "rows": [{"name": r["name"], "refused": r["why"] == REFUSED, "cost": r["cost"],
                      "s": round(r["cost"] / mx, 4) if r["why"] != REFUSED else 0} for r in s["rows"]],
        })
    if [r["name"] for r in out[0]["rows"]] != [r["name"] for r in out[1]["rows"]]:
        raise SystemExit("atlas_anime: the two decisions list different engines")
    return out


def captions(J):
    a, b = J
    refused = [LOWER[r["name"]] for r in a["rows"] if r["refused"]]
    costs = lambda j: ", ".join(f"{LOWER[r['name']]} {r['cost']:,}" for r in j["rows"] if not r["refused"])
    wn = lambda j: LOWER[j["rows"][j["win"]]["name"]]
    meas = lambda j: (f"Completion: measured {j['meas']:,} cycles against {j['pred']:,} predicted, so the "
                      f"{wn(j)}'s factor moves {j['k0']} → {j['k1']} (64 = exact).")
    # (timeline position, text); the positions are the scene's own clock, 0..10000
    return [
        (0, f"Job 1 arrives: a 128-bit descriptor over SPI asks for {a['op']} on {a['dt']}, {a['size']}."),
        (1550, f"Eligibility before cost: the {' and the '.join(refused)} cannot run {a['op']} on {a['dt']}, "
               f"so they are refused before any cost is compared."),
        (2850, f"The roofline model costs every eligible engine: {costs(a)}."),
        (3700, f"The cheapest wins: the {wn(a)}, by a margin of {a['margin']}, and gets tag {a['tag']}."),
        (4850, meas(a)),
        (5900, f"Job 2 arrives through the same interface: {b['op']} on {b['dt']}, now {b['size']}."),
        (6950, f"Costed again: {costs(b)}."),
        (7750, f"The work switches engines: the {wn(b)} wins by {b['margin']} and gets tag {b['tag']}."),
        (8850, meas(b)),
    ]


# Two layouts of the same scene, one wide and one tall for narrow screens; the
# script animates whichever is shown. Every edge is orthogonal.
WIDE = dict(W=1200, H=640, hx=40, hy=118, hdx=38, hdy=40, chy=286, chx=(40, 140, 236),
            gx=40, gy=346, gp=27, gs=21, mx=470, my=220, mw=200, mh=200,
            feed="M352 320 H470", rx=780, ry=112, rdy=96, tw=300, vx=1090,
            wire="M670 320 H710 V{y} H740", px=740, msx=470, msy=566, mlines=1, name_dy=0)
TALL = dict(W=380, H=930, hx=22, hy=88, hdx=19, hdy=30, chy=222, chx=(22, 100, 168),
            gx=240, gy=64, gp=14, gs=11, mx=80, my=292, mw=220, mh=126,
            feed="M190 256 V292", rx=74, ry=478, rdy=78, tw=214, vx=296,
            wire="M190 418 V444 H16 V{y} H40", px=40, msx=22, msy=852, mlines=2, name_dy=0)

DIAMOND = "M0 -12 L12 0 L0 12 L-12 0 Z"
PILL = "M-14 -12 H14 A12 12 0 0 1 14 12 H-14 A12 12 0 0 1 -14 -12 Z"


def scene_svg(J, L, cls, label):
    a, b = J
    W, H = L["W"], L["H"]
    o = [f'<svg class="sw-svg {cls}" viewBox="0 0 {W} {H}" role="img" aria-label="{esc(label)}">',
         f'<defs><pattern id="sw-dots-{cls}" width="18" height="18" patternUnits="userSpaceOnUse">'
         f'<circle cx="1" cy="1" r="1" fill="var(--line)"/></pattern></defs>',
         f'<rect width="{W}" height="{H}" fill="url(#sw-dots-{cls})" opacity=".55"/>']
    # the descriptor: 32 hex digits of each recorded 128-bit word, four rows of eight
    o.append(f'<text class="sw-h" x="{L["hx"]}" y="{L["hy"] - 42}">Descriptor · 128 bits</text>')
    for k, j in ((1, a), (2, b)):
        o.append(f'<g class="sw-nibs n{k}">')
        for i, ch in enumerate(j["wd"]):
            x = L["hx"] + (i % 8) * L["hdx"] + (6 if i % 8 >= 4 else 0)
            y = L["hy"] + (i // 8) * L["hdy"]
            o.append(f'<text class="nib" x="{x}" y="{y}">{ch}</text>')
        o.append("</g>")
    # field chips: operation, data type, size (the size changes between the jobs)
    chips = [("op", a["op"]), ("dt", a["dt"]), ("s1", a["size"]), ("s2", b["size"])]
    for key, txt in chips:
        x = L["chx"][min(2, ["op", "dt", "s1", "s2"].index(key))]
        w = 16 + 10.5 * len(txt)
        o.append(f'<g class="chip c-{key}"><rect x="{x}" y="{L["chy"] - 20}" width="{w:.0f}" height="30" rx="15"/>'
                 f'<text x="{x + w / 2:.1f}" y="{L["chy"]}">{esc(txt)}</text></g>')
    # the output tile, one square per element: 4x4 for job 1 inside the 8x8 of job 2
    o.append('<g class="sw-grid">')
    n2 = b["m"]
    for r in range(n2):
        for c in range(b["n"]):
            first = r < a["m"] and c < a["n"]
            o.append(f'<rect class="cell{" a" if first else ""}" x="{L["gx"] + c * L["gp"]}" '
                     f'y="{L["gy"] + r * L["gp"]}" width="{L["gs"]}" height="{L["gs"]}" rx="3"/>')
    o.append("</g>")
    # the feed into the MUX
    o.append(f'<path class="feed" d="{L["feed"]}"/>')
    # MOM: the Mathematical Operation MUX, with its three stages
    mx, my, mw, mh = L["mx"], L["my"], L["mw"], L["mh"]
    o.append(f'<g class="mom"><rect x="{mx}" y="{my}" width="{mw}" height="{mh}" rx="14"/>'
             f'<text class="mom-t" x="{mx + mw / 2}" y="{my + 40}">MOM</text>'
             f'<text class="mom-s" x="{mx + mw / 2}" y="{my + 62}">Mathematical Operation MUX</text>')
    stages = ("Eligible?", "Cost", "Cheapest")
    if mh >= 180:
        for i, s in enumerate(stages):
            y = my + 100 + i * 30
            o.append(f'<circle class="lt" cx="{mx + 34}" cy="{y - 5}" r="7"/><circle class="lit l{i}" cx="{mx + 34}" cy="{y - 5}" r="7"/>'
                     f'<text class="mom-l" x="{mx + 52}" y="{y}">{i + 1} · {s}</text>')
    else:
        for i, s in enumerate(stages):
            x = mx + (12, 86, 134)[i]
            o.append(f'<circle class="lt" cx="{x + 4}" cy="{my + 96}" r="6"/><circle class="lit l{i}" cx="{x + 4}" cy="{my + 96}" r="6"/>'
                     f'<text class="mom-l" x="{x + 14}" y="{my + 101}">{s}</text>')
    o.append("</g>")
    # engine rows; the highlight sits on job 2's winner and the script moves it
    ys = [L["ry"] + i * L["rdy"] for i in range(len(a["rows"]))]
    wy = ys[b["win"]]
    o.append(f'<rect class="winbg" x="{L["rx"] - 12}" y="{wy - 26}" width="{L["vx"] - L["rx"] + 80}" height="{L["rdy"] - 14}" rx="10"/>')
    for i, (ra, rb) in enumerate(zip(a["rows"], b["rows"])):
        y = ys[i]
        ty = y + 12
        cy = ty + 11
        o.append(f'<path class="wire" d="{L["wire"].format(y=cy)}"/>')
        o.append(f'<g class="row r-{ROLE.get(ra["name"], "control")}{" refused" if ra["refused"] else ""}">'
                 f'<text class="nm" x="{L["rx"]}" y="{y + 2}">{esc(NAMES.get(ra["name"], ra["name"]))}</text>'
                 f'<rect class="track" x="{L["rx"]}" y="{ty}" width="{L["tw"]}" height="22" rx="11"/>')
        if ra["refused"]:
            o.append(f'<path class="bad" d="{L["wire"].format(y=cy)}"/>'
                     f'<g transform="translate({L["rx"] + 14} {cy})"><g class="xmark"><path d="M-6 -6l12 12M6 -6l-12 12"/></g></g>'
                     f'<text class="why" x="{L["rx"] + 32}" y="{cy + 5}">cannot run {esc(a["op"])} on {esc(a["dt"])}</text>')
        else:
            o.append(f'<rect class="swbar" data-i="{i}" x="{L["rx"]}" y="{ty}" width="{L["tw"]}" height="22" rx="11" '
                     f'style="transform:scaleX({rb["s"]})"/>'
                     f'<text class="val" data-i="{i}" x="{L["vx"]}" y="{cy + 6}">{rb["cost"]:,}</text>')
        o.append("</g>")
    # the dispatch edges, one per decision; the job token above them; the tags on top
    hy = [ys[j["win"]] + 23 for j in (a, b)]
    for k in (1, 2):
        o.append(f'<path class="hot h{k}" d="{L["wire"].format(y=hy[k - 1])}"/>')
    o.append(f'<g class="morphs" opacity="0" aria-hidden="true"><path class="m-dia" d="{DIAMOND}"/><path class="m-pill" d="{PILL}"/></g>'
             f'<g class="tok"><path class="tokp" d="{DIAMOND}"/></g>')
    o.append(f'<path class="pill-static" transform="translate({L["px"]} {hy[1]})" d="{PILL}"/>')
    for k, j in ((1, a), (2, b)):
        o.append(f'<text class="tagt t{k}" x="{L["px"]}" y="{hy[k - 1] + 4}">tag {j["tag"]}</text>')
    # completion and recalibration, one panel per job
    for k, j in ((1, a), (2, b)):
        w = NAMES[j["rows"][j["win"]]["name"]]
        l1 = f"Measured {j['meas']:,} cycles · predicted {j['pred']:,}"
        l2 = f"{w}'s factor {j['k0']} → "
        x, y = L["msx"], L["msy"]
        if L["mlines"] == 1:
            body = (f'<text x="{x}" y="{y}">{esc(l1)} · {esc(l2)}<tspan class="kv">{j["k1"]}</tspan>'
                    f'<tspan class="dim"> (64 = exact)</tspan></text>')
        else:
            body = (f'<text x="{x}" y="{y}">{esc(l1)}</text>'
                    f'<text x="{x}" y="{y + 26}">{esc(l2)}<tspan class="kv">{j["k1"]}</tspan><tspan class="dim"> (64 = exact)</tspan></text>')
        o.append(f'<g class="meas m{k}">{body}</g>')
    o.append("</svg>")
    return "".join(o)


def section(cx):
    if not cx:
        return ""
    J = jobs(cx)
    caps = captions(J)
    a, b = J
    label = (f"Two recorded decisions. {caps[0][1]} {caps[2][1]} {caps[3][1]} "
             f"{caps[5][1]} {caps[6][1]} {caps[7][1]}")
    data = {"caps": caps, "jobs": [{"win": j["win"], "tag": j["tag"], "k0": j["k0"], "k1": j["k1"],
                                    "rows": [{"refused": r["refused"], "cost": r["cost"], "s": r["s"]} for r in j["rows"]]}
                                   for j in J]}
    steps = "".join(f"<li>{esc(t)}</li>" for _, t in caps)
    return f"""
  <div class="wrap swhead"><p class="eyebrow">Switching, recorded</p>
  <h2 id="h-switch">Same interface, a different engine</h2>
  <p class="muted"><span class="kind">Recorded RTL Trace</span> Two jobs from one passing run of
  <code>{esc(cx.get('test', 'test_roofline_crossover'))}</code>, replayed as you scroll: the descriptor's
  real bits, the refused engines, every cost and both calibrations come from the recording. Only the size changes,
  and the work moves from the {esc(LOWER[a['rows'][a['win']]['name']])} to the {esc(LOWER[b['rows'][b['win']]['name']])}.</p></div>
  <div class="switch" id="switch" data-sw='{esc(json.dumps(data, ensure_ascii=False, separators=(",", ":")))}'>
    <div class="sw-pin"><div class="wrap">
      <figure class="sw-stage" aria-labelledby="h-switch">
        {scene_svg(J, WIDE, "sw-wide", label)}
        {scene_svg(J, TALL, "sw-tall", label)}
      </figure>
      <div class="sw-foot" aria-hidden="true"><ol class="sw-dots">{"".join("<li></li>" for _ in caps)}</ol>
        <p class="sw-cap">{esc(caps[-1][1])}</p></div>
    </div></div>
  </div>
  <div class="wrap"><details class="sw-text"><summary>Text version of this animation</summary><ol>{steps}</ol>
  <p class="small">Source: <code>docs/atlas/traces/crossover.json</code>, recorded by <code>{esc(cx.get('command', ''))}</code>.</p></details></div>
"""


CSS = r"""
/* ---- the switch scene (anime.js, scroll-scrubbed) ---- */
.swhead{padding-top:var(--sp-6)}
.switch{position:relative}
.sw-pin .wrap{display:flex;flex-direction:column;justify-content:center;gap:var(--sp-2)}
.switch.live{height:520vh}
.switch.live .sw-pin{position:sticky;top:var(--hh,0px);height:calc(100svh - var(--hh,0px));display:flex;align-items:center}
.switch.live .sw-pin .wrap{width:100%}
.sw-stage{margin:0;background:var(--surface);border-radius:var(--r);padding:var(--sp-3);overflow:hidden}
.sw-svg{display:block;width:100%;height:auto;max-height:calc(100svh - var(--hh,0px) - 7.5rem);margin:0 auto}
.sw-tall{display:none;max-width:460px}
@media (max-width:860px){.sw-wide{display:none}.sw-tall{display:block}}
.sw-svg text{font-family:var(--sans);fill:var(--ink)}
.sw-h{font-size:15px;font-weight:600;fill:var(--ink2)!important;letter-spacing:.04em;text-transform:uppercase}
.sw-svg .nib{font:600 24px var(--mono);fill:var(--signal)}
.sw-tall .nib{font-size:17px}
.sw-nibs.n1{opacity:0}
.chip rect{fill:var(--signal-t);stroke:var(--signal);stroke-width:1.2}
.chip text{font:600 15px var(--mono);text-anchor:middle;fill:var(--ink)}
.chip.c-s1{opacity:0}
.cell{fill:var(--compute);opacity:.85;transform-box:fill-box;transform-origin:center}
.cell.a{fill:var(--signal)}
.feed,.wire,.hot,.bad{fill:none;stroke-linejoin:round;stroke-linecap:round}
.feed{stroke:var(--signal);stroke-width:3}
.wire{stroke:var(--line);stroke-width:2}
.bad{stroke:var(--danger);stroke-width:2.5;opacity:.85}
.hot{stroke:var(--control);stroke-width:4}
.hot.h1{opacity:0}
.mom rect{fill:var(--raised);stroke:var(--control);stroke-width:2}
.mom-t{font-size:30px;font-weight:800;text-anchor:middle;letter-spacing:.06em}
.mom-s{font-size:12.5px;text-anchor:middle;fill:var(--ink2)!important}
.mom-l{font-size:14px;fill:var(--ink2)!important}
.sw-tall .mom-l{font-size:12px}
.lt{fill:none;stroke:var(--line);stroke-width:2}
.lit{fill:var(--control)}
.winbg{fill:var(--control-t);stroke:var(--control);stroke-width:1.5}
.row .nm{font-size:17px;font-weight:600}
.sw-tall .row .nm{font-size:15px}
.track{fill:var(--bg);stroke:var(--line);stroke-width:1}
.row.refused .track{stroke-dasharray:4 4;fill:none}
.swbar{transform-box:fill-box;transform-origin:left center}
.r-signal .swbar{fill:var(--signal)}.r-memory .swbar{fill:var(--memory)}.r-compute .swbar{fill:var(--compute)}
.val{font:600 17px var(--sans);font-variant-numeric:tabular-nums}
.xmark{transform-box:fill-box;transform-origin:center}
.xmark path{stroke:var(--danger);stroke-width:2.6;stroke-linecap:round;fill:none}
.why{font-size:14px;fill:var(--danger)!important}
.tagt{font:700 12px var(--mono);text-anchor:middle;fill:var(--bg)!important;opacity:0}
.tagt.t2{opacity:1}
.tok{opacity:0}.pill-static{fill:var(--control)}.switch.live .pill-static{display:none}.tokp{fill:var(--control);stroke:var(--bg);stroke-width:1.5}
.meas text{font-size:16px}.meas .kv{font-weight:800;fill:var(--control)}.meas .dim{fill:var(--ink2)}
.sw-tall .meas text{font-size:14px}
.meas.m1{opacity:0}
.sw-foot{display:flex;align-items:center;gap:var(--sp-3);min-height:3.2rem}
.sw-cap{margin:0;font-size:var(--fs-2);color:var(--ink);max-width:70ch}
.sw-dots{display:none;list-style:none;margin:0;padding:0;gap:6px;flex:none}
.sw-dots li{width:8px;height:8px;border-radius:50%;background:var(--line);transition:background-color .2s,transform .2s}
.sw-dots li.on{background:var(--control);transform:scale(1.3)}
.switch.live .sw-dots{display:flex}
.sw-text{margin:var(--sp-3) 0 var(--sp-5)}.sw-text summary{cursor:pointer;font-weight:600}
@media (max-width:520px){.sw-foot{flex-direction:column;align-items:flex-start;gap:var(--sp-1)}.sw-cap{font-size:var(--fs-1)}}
@media (prefers-reduced-motion:reduce){.switch.live{height:auto}.switch.live .sw-pin{position:static;height:auto}}
@media print{.switch.live{height:auto}.switch.live .sw-pin{position:static;height:auto}}
"""

JS = r"""
(()=>{
// anime.js: the switch scene, scrubbed by scroll; the title; the blueprint's wires
const A=window.anime;if(!A)return;
const RM=matchMedia('(prefers-reduced-motion: reduce)'),NW=matchMedia('(max-width: 860px)');
// ---------- the title: letters rise from the centre once the die is ready
const h1=document.getElementById('h-overview');
if(h1&&!RM.matches){let ran=false;const go=()=>{if(ran)return;ran=true;
  const s=A.splitText(h1,{chars:true});
  A.animate(s.chars,{translateY:['0.55em','0em'],opacity:[0,1],rotateX:[-70,0],duration:1100,ease:'outExpo',delay:A.stagger(55,{from:'center',start:120}),
    onComplete:()=>s.revert()})};
  document.addEventListener('atlas:ready',go,{once:true});setTimeout(go,4100)}
// ---------- the blueprint: every bus drawn in, in turn, the first time it is seen
const bp=document.querySelector('.bp-fig');
if(bp&&!RM.matches){const io=new IntersectionObserver(es=>{if(!es.some(e=>e.isIntersecting))return;io.disconnect();
  const w=A.svg.createDrawable(bp.querySelectorAll('.bp-w'));
  A.animate(w,{draw:['0 0','0 1'],duration:900,ease:'inOutQuad',delay:A.stagger(45)})},{threshold:.2});io.observe(bp)}
// ---------- the switch scene
const root=document.getElementById('switch');if(!root)return;
const D=JSON.parse(root.dataset.sw),caps=D.caps,J=D.jobs;
const cap=root.querySelector('.sw-cap'),dots=[...root.querySelectorAll('.sw-dots li')];
let scope=null,tl=null,cur=0,goal=0,raf=0;
const hh=()=>{const h=document.querySelector('header.top');const st=h&&getComputedStyle(h).position==='sticky';
  root.style.setProperty('--hh',(st?h.offsetHeight:0)+'px')};
const fmt=v=>Math.round(v).toLocaleString('en-US');
function build(){
  if(scope){scope.revert();scope=null;tl=null}
  const live=!RM.matches;root.classList.toggle('live',live);
  if(!live){cap.textContent=caps[caps.length-1][1];return}
  hh();
  const svg=root.querySelector(NW.matches?'.sw-tall':'.sw-wide');
  scope=A.createScope({root:svg}).add(()=>{
    const $=s=>[...svg.querySelectorAll(s)],one=s=>svg.querySelector(s);
    const [a,b]=J,win=[a.win,b.win];
    const rowY=i=>{const t=svg.querySelectorAll('.row .track')[i];return +t.getAttribute('y')};
    const off1=rowY(a.win)-rowY(b.win);
    const nib1=$('.n1 .nib'),nib2=$('.n2 .nib'),cells=$('.cell'),bars=$('.swbar');
    const vals=$('.val').map(el=>({el,i:+el.dataset.i,v:0}));
    const kv=$('.meas .kv').map((el,k)=>({el,v:J[k].k0}));
    const tok=one('.tok'),tokp=one('.tokp'),feedEl=one('.feed'),h1=one('.hot.h1'),h2=one('.hot.h2');
    const feed=A.svg.createDrawable(feedEl),wires=A.svg.createDrawable($('.wire')),bad=A.svg.createDrawable($('.bad'));
    const hot1=A.svg.createDrawable(h1),hot2=A.svg.createDrawable(h2);
    // the start of the story: nothing drawn yet
    A.set([...nib1,...nib2],{opacity:0});A.set($('.chip'),{opacity:0});A.set(cells,{scale:0});
    A.set($('.lit'),{opacity:0});A.set($('.xmark'),{scale:0});A.set($('.why'),{opacity:0});
    A.set(bars,{scaleX:0});A.set(one('.winbg'),{opacity:0,translateY:off1});A.set($('.tagt'),{opacity:0});
    A.set($('.meas'),{opacity:0});A.set(tok,{opacity:0});A.set($('.n1,.n2'),{opacity:1});
    A.set([...feed,...wires,...bad,...hot1,...hot2],{draw:'0 0'});A.set([h1,h2],{opacity:1});
    vals.forEach(o=>o.el.textContent='');
    let ci=-1;
    const upd=t=>{vals.forEach(o=>o.el.textContent=o.v>0?fmt(o.v):'');kv.forEach(o=>o.el.textContent=fmt(o.v));
      const now=t.currentTime;let i=0;for(let k=0;k<caps.length;k++)if(now>=caps[k][0]-1)i=k;
      if(i!==ci){ci=i;cap.textContent=caps[i][1];dots.forEach((d,k)=>d.classList.toggle('on',k===i))}};
    tl=A.createTimeline({autoplay:false,defaults:{ease:'outQuart',duration:600},onUpdate:upd,onRender:upd});
    const mp=el=>A.svg.createMotionPath(el);
    const verdict=(j,k,t0,hot,tag,meas)=>{
      tl.add(one('.lit.l2'),{opacity:[0,1],duration:250},t0)
        .add(one('.winbg'),{opacity:[0,1],translateY:k?[off1,0]:[off1,off1],duration:500},t0+50)
        .add(hot,{draw:['0 0','0 1'],duration:500,ease:'inOutSine'},t0+50)
        .add(tok,{...mp(k?h2:h1),opacity:[1,1],duration:650,ease:'inOutSine'},t0+100)
        .add(tokp,{d:A.svg.morphTo(one('.m-pill')),duration:400,ease:'outBack(1.4)'},t0+750)
        .add(tag,{opacity:[0,1],duration:250},t0+950)
        .add(meas,{opacity:[0,1],translateY:[12,0]},t0+1150)
        .add(kv[k],{v:[J[k].k0,J[k].k1],duration:700,ease:'outCubic'},t0+1300)};
    // job 1: bits, fields and tile arrive
    tl.add(nib1,{opacity:[0,1],translateY:[-18,0],delay:A.stagger(14)},0)
      .add($('.c-op,.c-dt,.c-s1'),{opacity:[0,1],translateX:[-14,0],delay:A.stagger(90)},250)
      .add(cells.filter(c=>c.classList.contains('a')),{scale:[0,1],ease:'outBack(1.7)',delay:A.stagger(35,{grid:[4,4],from:'center'})},200)
      // into the MUX
      .add(feed,{draw:['0 0','0 1'],duration:450,ease:'inOutSine'},850)
      .add(tok,{...mp(feedEl),opacity:[0,1],duration:600,ease:'inOutSine'},900)
      // eligibility first
      .add(one('.lit.l0'),{opacity:[0,1],duration:250},1550)
      .add(wires,{draw:['0 0','0 1'],duration:500,ease:'inOutSine',delay:A.stagger(70)},1600)
      .add(bad,{draw:['0 0','0 1'],duration:450,delay:A.stagger(90)},2050)
      .add($('.xmark'),{scale:[0,1],rotate:[-90,0],ease:'outBack(2)',delay:A.stagger(90)},2200)
      .add($('.why'),{opacity:[0,1],translateX:[-10,0],delay:A.stagger(90)},2300)
      // then cost
      .add(one('.lit.l1'),{opacity:[0,1],duration:250},2850)
      .add(bars,{scaleX:el=>[0,a.rows[+el.dataset.i].s],duration:850,ease:'outExpo',delay:A.stagger(110)},2900)
      .add(vals,{v:o=>[0,a.rows[o.i].cost],duration:850,ease:'outExpo',delay:A.stagger(110)},2900);
    verdict(a,0,3700,hot1,one('.tagt.t1'),one('.meas.m1'));
    // job 2: the same interface, a bigger job
    tl.add([one('.tagt.t1'),one('.meas.m1'),...$('.lit')],{opacity:0,duration:300},5900)
      .add(tok,{opacity:0,duration:200},5900)
      .add(tokp,{d:A.svg.morphTo(one('.m-dia')),duration:300},5950)
      .add(hot1,{draw:['0 1','1 1'],duration:400},5900)
      .add(one('.winbg'),{opacity:0,duration:300},5900)
      .add(nib1,{opacity:[1,0],translateY:[0,18],delay:A.stagger(8),duration:350},5900)
      .add(nib2,{opacity:[0,1],translateY:[-18,0],delay:A.stagger(8),duration:400},6050)
      .add(one('.c-s1'),{opacity:[1,0],translateY:[0,10],duration:300},5950)
      .add(one('.c-s2'),{opacity:[0,1],translateY:[-10,0],duration:350},6150)
      .add(cells,{scale:el=>el.classList.contains('a')?[1,1]:[0,1],ease:'outBack(1.7)',delay:A.stagger(16,{grid:[8,8],from:'center'})},6050)
      .add(tok,{...mp(feedEl),opacity:[0,1],duration:600,ease:'inOutSine'},6350)
      .add(one('.lit.l0'),{opacity:[0,1],duration:250},6950)
      .add(one('.lit.l1'),{opacity:[0,1],duration:250},7000)
      .add(bars,{scaleX:el=>[a.rows[+el.dataset.i].s,b.rows[+el.dataset.i].s],duration:850,ease:'inOutExpo',delay:A.stagger(110)},7000)
      .add(vals,{v:o=>[a.rows[o.i].cost,b.rows[o.i].cost],duration:850,ease:'inOutExpo',delay:A.stagger(110)},7000);
    verdict(b,1,7750,hot2,one('.tagt.t2'),one('.meas.m2'));
    const pad={p:0};tl.add(pad,{p:[0,1],duration:600},9600);
    upd(tl);
  });
  cur=-1;place()}
build();RM.addEventListener('change',build);NW.addEventListener('change',build);
// scroll-linked playback: the pinned stretch of page is the timeline; the playhead eases toward the scroll
// position, one seek per frame and only while the scene is on screen
function place(){if(!tl)return;const r=root.getBoundingClientRect(),run=r.height-innerHeight;
  if(r.bottom<0||r.top>innerHeight||run<=0)return;goal=Math.max(0,Math.min(1,-r.top/run))*tl.duration;
  if(cur<0)cur=goal;if(!raf)raf=requestAnimationFrame(step)}
function step(){raf=0;if(!tl)return;cur+=(goal-cur)*0.2;if(Math.abs(goal-cur)<2)cur=goal;tl.seek(cur);if(cur!==goal)raf=requestAnimationFrame(step)}
addEventListener('scroll',place,{passive:true});
addEventListener('resize',()=>{hh();place()});addEventListener('hashchange',()=>setTimeout(()=>{hh();place()},60));
})();
"""
