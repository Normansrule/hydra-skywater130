"""Chip bring-up runbook, parsed from docs/bringup/chip-bringup.md.

Nothing here is typed in by hand: steps, pass tests, rehearsals and bench rules
come from the plan, and every make target it names must exist in the Makefile.
The log a reader keeps stays in their browser. Where the plan is not in the
tree yet, steps() is empty and the page shows nothing in its place.
"""
import html
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
DOC = ROOT / "docs/bringup/chip-bringup.md"


def esc(s):
    return html.escape(str(s), quote=True)


def cap(s):
    return s[:1].upper() + s[1:]


def md(s):
    """The plan's inline Markdown: code and bold."""
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", esc(s))
    return re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", s)


def steps():
    if not DOC.exists():
        return []
    t = DOC.read_text()
    rows = [[c.strip() for c in ln.strip().strip("|").split("|")] for ln in t.splitlines() if re.match(r"\|\s*\d+\s*\|", ln)]
    if [r[0] for r in rows] != [str(i) for i in range(len(rows))] or not rows or any(len(r) != 5 for r in rows):
        raise SystemExit("atlas_runbook: the step table in chip-bringup.md is not five columns numbered from 0")
    have = set(re.findall(r"^([\w-]+):", (ROOT / "Makefile").read_text(), re.M))
    for tgt in re.findall(r"`make ([\w-]+)`", t):
        if tgt not in have:
            raise SystemExit(f"atlas_runbook: chip-bringup.md names make {tgt}, which the Makefile does not have")
    return [dict(zip(("n", "step", "how", "ok", "reh"), r)) for r in rows]


def kind(s):
    """What stands behind a step today: a simulation, or nothing before silicon."""
    if "needs silicon" in s["reh"]:
        return "plan", "Needs silicon"
    if s["reh"].startswith("("):
        return "plan", "Needs the board"
    return "rtl", "Rehearsed in simulation"


def rules():
    t = DOC.read_text().split("## Rules for the bench", 1)[1].split("\n## ", 1)[0]
    return [" ".join(x.split()) for x in re.split(r"\n- ", "\n" + t.strip())[1:]]


def section():
    S = steps()
    if not S:
        return ""
    sim = sum(kind(s)[0] == "rtl" for s in S)
    cards = "".join(
        f'<li class="rb-s" data-n="{s["n"]}"><div class="rb-h"><span class="rb-n" aria-hidden="true">{s["n"]}</span><h4 id="rb-{s["n"]}">{md(s["step"][0].upper() + s["step"][1:])}</h4>'
        f'<span class="rb-k k-{kind(s)[0]}">{kind(s)[1]}</span></div>'
        f'<dl><dt>Do</dt><dd>{md(cap(s["how"]))}</dd><dt>Pass when</dt><dd>{md(cap(s["ok"]))}</dd>'
        + (f'<dt>Rehearsal</dt><dd>{md(cap(s["reh"]))}</dd>' if kind(s)[0] == "rtl" else "") +
        f'</dl><div class="rb-log" role="group" aria-labelledby="rb-{s["n"]}"><input type="text" aria-label="Measured value, instrument and probe point" placeholder="Measured value, instrument, probe point">'
        '<button type="button" data-r="pass">Pass</button><button type="button" data-r="fail">Fail</button></div></li>' for s in S)
    return f"""<section class="rb" id="runbook" aria-labelledby="h-rb">
  <h3 id="h-rb">Chip bring-up runbook</h3>
  <p class="muted">A plan: there is no chip and no board yet, and nothing below has been done on hardware. {sim} of the {len(S)} steps are already
  rehearsed in simulation, most of them through the chip's pads. The steps are from <code>docs/bringup/chip-bringup.md</code>.</p>
  <details class="rb-rules"><summary>Rules for the bench</summary><ul>{"".join(f"<li>{md(r)}</li>" for r in rules())}</ul></details>
  <div class="rb-bar" hidden><p id="rb-st" role="status"></p><button type="button" id="rb-copy">Copy log</button><button type="button" id="rb-clear">Clear log</button></div>
  <ol class="rb-list">{cards}</ol>
</section>"""


CSS = r"""
.rb{margin-top:var(--sp-6);scroll-margin-top:100px}.rb-rules{margin:var(--sp-3) 0}.rb-rules li{margin:6px 0;max-width:72ch}
.rb-bar{display:flex;flex-wrap:wrap;gap:var(--sp-2);align-items:center;margin:var(--sp-3) 0}.rb-bar[hidden]{display:none}.rb-bar p{margin:0;flex:1 1 260px;font-weight:600}
.rb-bar button,.rb-log button{font:600 var(--fs-2) var(--sans);min-height:44px;padding:0 16px;border:0;border-radius:999px;background:var(--raised);color:var(--ink);cursor:pointer}
.rb-bar button:hover,.rb-log button:hover:not(:disabled){background:var(--line)}
.rb-list{list-style:none;margin:0;padding:0;display:grid;gap:var(--sp-3);grid-template-columns:repeat(auto-fill,minmax(min(100%,360px),1fr))}
.rb-s{background:var(--surface);border-radius:var(--r);padding:var(--sp-4);display:flex;flex-direction:column;gap:var(--sp-2);min-width:0}
.rb-h{display:flex;flex-wrap:wrap;align-items:center;gap:8px 10px}.rb-h h4{margin:0;flex:1 1 120px;font-size:var(--fs-3)}
.rb-n{flex:none;width:32px;height:32px;border-radius:50%;display:grid;place-items:center;font:700 14px var(--mono);background:var(--control-t);color:var(--control)}
.rb-k{font:600 12px/1 var(--sans);padding:6px 10px;border-radius:999px;border:1px solid}.rb-k.k-rtl{color:var(--signal);background:var(--signal-t)}.rb-k.k-plan{color:var(--ink2);border-style:dashed}
.rb-s dl{margin:0;font-size:var(--fs-2);flex:1}.rb-s dt{font-weight:650;margin-top:6px}.rb-s dd{margin:0;color:var(--ink2);overflow-wrap:anywhere}
.rb-log{display:none;grid-template-columns:1fr 1fr;gap:8px;margin-top:var(--sp-2)}.rb.live .rb-log{display:grid}
.rb-log input{grid-column:1/-1;min-width:0;box-sizing:border-box;min-height:44px;font:500 var(--fs-2) var(--sans);color:var(--ink);background:var(--raised);border:1px solid var(--line);border-radius:10px;padding:0 10px}
.rb-log :disabled{opacity:.45;cursor:not-allowed}.rb-log button[aria-pressed="true"][data-r="pass"]{background:var(--ok);color:var(--ground,var(--surface))}
.rb-log button[aria-pressed="true"][data-r="fail"]{background:var(--danger);color:var(--ground,var(--surface))}
@media print{.rb-log,.rb-bar{display:none!important}}
"""

JS = r"""
(()=>{const R=document.getElementById('runbook');if(!R)return;const KEY='hydra-runbook',L=[...R.querySelectorAll('.rb-s')],st=document.getElementById('rb-st');
let D={};try{D=JSON.parse(localStorage.getItem(KEY))||{}}catch(e){}
const save=()=>{try{localStorage.setItem(KEY,JSON.stringify(D))}catch(e){}};
R.classList.add('live');R.querySelector('.rb-bar').hidden=false;
const title=n=>L[n].querySelector('h4').textContent;
// the plan's own rules: in order, stop at a failure, and no pass without a recorded result
function draw(){let next=L.findIndex((_,n)=>(D[n]||{}).r!=='pass');if(next<0)next=L.length;
  L.forEach((li,n)=>{const d=D[n]||{},i=li.querySelector('input'),off=n>next;if(document.activeElement!==i)i.value=d.v||'';i.disabled=off;
    li.querySelectorAll('button').forEach(b=>{b.setAttribute('aria-pressed',String(d.r===b.dataset.r));b.disabled=off||(b.dataset.r==='pass'&&!(d.v||'').trim())})});
  const f=D[next]&&D[next].r==='fail';
  st.textContent=next===L.length?'Every step passed in your log.':f?`Stopped at step ${next}, ${title(next)}. Find the cause before going on.`:`Next: step ${next}, ${title(next)}. Write down the measurement, then mark it.`}
L.forEach((li,n)=>{const i=li.querySelector('input');
  i.addEventListener('input',()=>{const d=D[n]=D[n]||{};d.v=i.value;if(!i.value.trim()&&d.r==='pass')delete d.r;save();draw()});
  li.querySelectorAll('button').forEach(b=>b.addEventListener('click',()=>{const d=D[n]=D[n]||{};if(d.r===b.dataset.r)delete d.r;else{d.r=b.dataset.r;d.t=new Date().toISOString()}save();draw()}))});
document.getElementById('rb-copy').onclick=async()=>{const c=s=>String(s).replace(/\|/g,'/'),t=['| step | name | result | measured | time |','|---|---|---|---|---|',
    ...L.map((_,n)=>{const d=D[n]||{};return `| ${n} | ${c(title(n))} | ${d.r||'not done'} | ${c(d.v||'')} | ${d.r&&d.t||''} |`})].join('\n');
  try{await navigator.clipboard.writeText(t);st.textContent='Log copied as a Markdown table.'}catch(e){st.textContent='This browser did not allow copying.'}};
document.getElementById('rb-clear').onclick=()=>{if(Object.keys(D).length&&!confirm('Clear your bring-up log? It cannot be restored.'))return;D={};save();draw()};
draw()})();
"""
