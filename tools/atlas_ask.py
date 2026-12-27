"""The "Ask the scheduler" tab: type in a job, see what every engine would cost and which one wins.

MODEL_JS is the scheduler's arithmetic (mom_features, mom_cost_engine and
mom_select) in JavaScript, bit for bit, saturation and dropped mantissas
included. tools/ask_vectors.py compares it with the RTL itself. Engine rows,
reset values, slots and the engine policies are read from the RTL here, so the
page cannot describe an engine the chosen target does not have.
"""
import html
import json
import pathlib
import re

import atlas_schematic

ROOT = pathlib.Path(__file__).resolve().parent.parent
ENGINES = ["CPU", "SIMD", "TPU", "NTT", "CRYPTO", "GPU"]          # mom_pkg engine_e order
LABEL = {"CPU": "CPU", "SIMD": "Vector", "TPU": "TPU", "NTT": "NTT", "CRYPTO": "Crypto", "GPU": "GPU"}
WIDTHS = [("pk", 4), ("ts", 12), ("bw", 4), ("eps", 8), ("dt", 6), ("op", 9)]      # eng_param_t, top down
OPS = ["Scalar code", "Element-wise", "Reduction", "Matrix multiply (GEMM)", "2-D convolution",
       "Fast Fourier transform (FFT)", "Number-theoretic transform (NTT)", "Cipher", "Hash"]
DTYPES = ["8-bit integer", "16-bit integer", "32-bit integer", "16-bit float", "32-bit float", "Polynomial mod q"]
PKG_OPS = ["SCALAR", "ELEMENT", "REDUCE", "GEMM", "CONV2D", "FFT", "NTT", "CIPHER", "HASH"]
PKG_DT = ["INT8", "INT16", "INT32", "FP16", "FP32", "POLY_Q"]


def esc(s):
    return html.escape(str(s), quote=True)


def _read(p):
    return (ROOT / p).read_text()


def _lit(s):
    """4'd7, 6'b000011 -> int"""
    m = re.fullmatch(r"\s*\d+'([bdh])([0-9a-fA-F_]+)\s*", s)
    return int(m[2].replace("_", ""), {"b": 2, "d": 10, "h": 16}[m[1]])


def _row(src, name):
    m = re.search(rf"\b{name}\s*=\s*\{{([^}}]*)\}}", src)
    if not m:
        return None
    vals = [_lit(x) for x in m[1].split(",")]
    if len(vals) != len(WIDTHS):
        raise SystemExit(f"atlas_ask: {name} has {len(vals)} fields, expected {len(WIDTHS)}")
    return {k: v for (k, _), v in zip(WIDTHS, vals)}


def pack(r):
    v = 0
    for k, w in WIDTHS:
        v = v << w | r[k]
    return v


def rom_rows():
    """The six reset rows of mom_param_rom.sv (the tile has the first five)."""
    src = _read("mom/rtl/mom_param_rom.sv")
    rows = [_row(src, "DEF_" + e) for e in ENGINES]
    if None in rows:
        raise SystemExit("atlas_ask: mom_param_rom.sv no longer has a default row for every engine")
    return rows


def global_reset():
    """{bw_dma_log2, eps_mem, e_shift} out of reset."""
    m = re.search(r"global_q\s*<=\s*\{([^}]*)\};", _read("tt/tile/src/rtl/hydra_tt_regs.sv"))
    a, b, c = (_lit(x) for x in m[1].split(","))
    return a << 8 | b << 4 | c


def qmax(path):
    """Jobs an engine may have waiting; the scheduler skips an engine that is full."""
    src = _read(path)
    m = re.search(r"mom_top #\([^;]*?\.QMAX\((\w+)\)", src, re.S)
    v = m and (m[1] if m[1].isdigit() else (re.search(rf"\b{m[1]}\s*=\s*(\d+)\s*[;,\n]", src) or [None, None])[1])
    if not v:
        raise SystemExit(f"atlas_ask: cannot read mom_top's QMAX in {path}")
    return int(v)


TILE_TOP = "tt/tile/src/tt_um_hydra_mom.sv"


def _enums():
    """The page's lists must be in the package's order."""
    src = _read("mom/rtl/mom_pkg.sv")
    for pre, names in (("ENG_", ENGINES), ("OPC_", PKG_OPS), ("DT_", PKG_DT)):
        got = {m[0]: int(m[1]) for m in re.findall(rf"\b{pre}(\w+)\s*=\s*\d'd(\d+)", src)}
        if got != {n: i for i, n in enumerate(names)}:
            raise SystemExit(f"atlas_ask: mom_pkg.sv {pre}* is {got}, not the list this page uses")


def policies():
    """engine_policy -> slot, from hydra_abi_v2.sv; AUTO is -1."""
    src = _read("sys/rtl/hydra_abi_v2.sv")
    out = [["Cheapest engine (AUTO)", -1]]
    for num, sl in re.findall(r"3'd(\d):[^\n]*?m\[(\w+)\]\s*=\s*1'b1", src):
        e = "GPU" if sl == "GPU_SLOT" else sl.replace("ENG_", "")
        if int(num) != len(out):
            raise SystemExit("atlas_ask: hydra_abi_v2.sv policies are not in order")
        out.append([f"{LABEL[e]} only", ENGINES.index(e)])
    if len(out) != 6:
        raise SystemExit(f"atlas_ask: found {len(out)} engine policies in hydra_abi_v2.sv, expected 6")
    return out


def targets():
    _enums()
    rom = rom_rows()
    p = atlas_schematic.sys_params()
    n = int(p["NENG"])
    sysrtl = _read("sys/rtl/hydra_sys_tile.sv")
    chip = [dict(r) for r in rom[:n]]
    real = [p.get(e + "_ENGINE", "0") != "0" for e in ENGINES[:n]]
    for e in ("NTT", "CRYPTO"):          # the chip rewrites these two rows after reset where it builds the engine
        r = _row(sysrtl, f"CHIP_{e}_ROW")
        if real[ENGINES.index(e)] and r:
            chip[ENGINES.index(e)] = r
    return {
        "chip": {"name": "OpenFrame chip", "rows": chip, "real": real,
                 "qmax": qmax("sys/rtl/hydra_sys_tile.sv"),
                 "pol": policies() if p.get("ABI_V2") == "1" else None},
        "tile": {"name": "Tiny Tapeout tile", "rows": rom[:5], "real": [False] * 5, "qmax": qmax(TILE_TOP), "pol": None},
    }


MODEL_JS = r"""
const big=BigInt, SAT=0xFFFF0000n, KS=6n;
const lg=v=>v>0?31-Math.clz32(v):0;
function momRow(h){let v=big('0x'+h);const f=w=>{const x=Number(v&((1n<<big(w))-1n));v>>=big(w);return x};
  const op=f(9),dt=f(6),eps=f(8),bw=f(4),ts=f(12),pk=f(4);return {pk,ts,bw,eps,dt,op}}
function momUnpack(h){const v=big('0x'+h),f=(lo,w)=>Number((v>>big(lo))&((1n<<big(w))-1n));
  return {op:f(124,4),dt:f(121,3),lat:f(119,2),pwr:f(117,2),m:f(101,16),n:f(85,16),k:f(69,16),bytes:f(45,24)}}
function momFeatures(wd){const {m,n,k:kk,op}=wd,q=lg(wd.bytes);
  const w=op===3||op===4?lg(m)+lg(n)+lg(kk)+1:op===5?2+lg(n)+lg(lg(n)):op===6?lg(n)+lg(lg(n))+1:op>=7?q:lg(m);
  return {lg_w:w,lg_q:q,lg_i:w-q}}
function momCost(wd,f,row,k,q,glob){
  const bw=big(glob>>8&15),em4=big(glob>>4&15),es=glob&15,lam=[-1,0,2,4][wd.pwr];
  const capable=!!((row.dt>>wd.dt&1)&&(row.op>>wd.op&1));
  const bwb=Math.max(0,Math.min(15,f.lg_i+row.bw));
  const att=bwb<row.pk?bwb:row.pk;
  const lt=Math.max(0,f.lg_w-att);
  const comp=lt>31?SAT:1n<<big(lt);
  const ss=wd.lat===3?2n:wd.lat===2?1n:0n;
  const setup=big(row.ts)<<ss;
  let tp=comp+setup+(big(wd.bytes)>>bw)+big(q);if(tp>SAT)tp=SAT;
  const e=tp>>24n?16n:tp>>16n?8n:0n, prod=((tp>>e)&0xFFFFn)*big(k), sh=e-KS;
  let cal=sh>=0n?prod<<sh:prod>>-sh;if(cal>>32n)cal=SAT;
  const net=Math.min(f.lg_w,31)+Math.max(lam,0)-es;
  const eo=f.lg_w>31||net>24?SAT:net>=0?big(row.eps)<<big(net):big(row.eps)>>big(-net);
  const ms=Math.max(lam,0)-es, raw=big(wd.bytes)*em4, em=ms>=0?raw<<big(ms):raw>>big(-ms);
  let en=lam<0?0n:eo+em;if(en>>32n)en=SAT;
  const J=cal+en;
  const cost=!capable?0xFFFFFFFFn:J>>32n?SAT:J;
  return {capable,tpred:Number(tp),cost:Number(cost),att,bwb,comp:Number(comp),setup:Number(setup),
    move:Number(big(wd.bytes)>>bw),cal:Number(cal),energy:Number(en)}}
function momAsk({wd,rows,k,q,elig,glob,qmax}){
  const f=momFeatures(wd),lanes=rows.map((r,e)=>momCost(wd,f,r,k[e],q[e],glob));
  let sel=-1;
  lanes.forEach((l,e)=>{l.may=l.capable&&!!(elig>>e&1);l.ok=l.may&&!(q[e]>=qmax);if(l.ok&&(sel<0||l.cost<lanes[sel].cost))sel=e});
  let snd=-1;lanes.forEach((l,e)=>{if(l.ok&&e!==sel&&(snd<0||l.cost<lanes[snd].cost))snd=e});
  return {...f,lanes,any:lanes.some(l=>l.may),sel,snd,margin:snd<0?0:lanes[snd].cost-lanes[sel].cost}}
"""


def _options(names):
    return "".join(f'<option value="{i}">{esc(n)}</option>' for i, n in enumerate(names))


# name, op, dtype, m, n, k: ordinary jobs, chosen to land on different engines
PRESETS = [("Small matrix", 3, 0, 4, 4, 4), ("Large matrix", 3, 0, 64, 64, 64), ("Add two arrays", 1, 2, 1024, 1, 1),
           ("Branchy code", 0, 2, 200, 1, 1), ("Polynomial transform", 6, 5, 1, 1024, 1), ("Hash a file block", 8, 2, 4096, 1, 1)]


def panel():
    import ask_vectors
    if not ask_vectors.OUT.exists():
        raise SystemExit("atlas_ask: docs/atlas/ask_vectors.json is missing; run python3 tools/ask_vectors.py")
    jobs = len(json.loads(ask_vectors.OUT.read_text())["jobs"])
    dec = len(ask_vectors.traces())
    t = targets()
    stand = [LABEL[ENGINES[i]] for i, r in enumerate(t["chip"]["real"]) if not r]
    note = (f" On the chip today the {' and '.join(stand)} slot{'s are still latency models' if len(stand) > 1 else ' is still a latency model'}." if stand else
            " All the chip's slots hold real engines.")
    data = json.dumps({"t": t, "glob": global_reset(), "names": [LABEL[e] for e in ENGINES], "presets": PRESETS}, separators=(",", ":"))
    num = lambda i, lab, lo, hi: (f'<div class="af" id="af-{i}"><label for="a-{i}">{lab}</label>'
                                  f'<input type="number" inputmode="numeric" id="a-{i}" min="{lo}" max="{hi}" step="1"></div>')
    return f"""<section class="panel wrap" id="ask" aria-labelledby="h-ask">
  <h2 id="h-ask">Ask the scheduler</h2>
  <p class="lead">Describe a job. The table shows what the Mathematical Operation MUX (MOM), the chip's hardware scheduler,
  would charge each engine for it, and which engine gets the work.</p>
  <p class="muted">This is the hardware's own arithmetic, not a sketch of it: the calculator gives the same answer as the scheduler's
  cost logic in simulation on {jobs:,} random jobs, and as {dec} decisions recorded from the tile. The engine speeds it starts from
  are nominal figures, not measurements: the TPU row assumes an 8 by 8 array, and the one built is 4 by 4. Calibration corrects
  them from measured times while the hardware runs.{esc(note)}</p>
  <div class="apre" role="group" aria-label="Example jobs"></div>
  <div class="agrid">
    <form class="aform" id="a-form" aria-label="The job" onsubmit="return false">
      <fieldset class="aseg"><legend>Target</legend>
        <label><input type="radio" name="a-t" value="chip" checked><span>OpenFrame chip, {len(t['chip']['rows'])} slots</span></label>
        <label><input type="radio" name="a-t" value="tile"><span>Tiny Tapeout tile, 5 slots</span></label></fieldset>
      <div class="af wide"><label for="a-op">Operation</label><select id="a-op">{_options(OPS)}</select></div>
      <div class="af wide"><label for="a-dt">Data type</label><select id="a-dt">{_options(DTYPES)}</select></div>
      {num('m', 'M', 0, 65535)}{num('n', 'N', 0, 65535)}{num('k', 'K', 0, 65535)}
      <div class="af wide"><label for="a-bytes">Bytes moved</label>
        <input type="number" inputmode="numeric" id="a-bytes" min="0" max="16777215" step="1" aria-describedby="a-bh">
        <small id="a-bh"></small></div>
      <div class="af"><label for="a-lat">Latency hint</label><select id="a-lat">{_options(['Throughput', 'Balanced', 'Low latency', 'Real time'])}</select></div>
      <div class="af"><label for="a-pwr">Power hint</label><select id="a-pwr">{_options(['Ignore energy', 'Balanced', 'Low power', 'Lowest power'])}</select></div>
      <div class="af wide" id="af-pol"><label for="a-pol">Engine policy</label><select id="a-pol"></select></div>
      <details class="wide"><summary>Engine state: queues and calibration</summary>
        <p class="muted">Jobs already waiting (a full queue takes no more), and the calibration factor: 64 means the prediction was right, 128 means the engine measured twice as slow.</p>
        <div class="astate" id="a-state"></div></details>
    </form>
    <div class="aout">
      <p class="averdict" id="a-verdict" role="status"></p>
      <div class="tablewrap" tabindex="0" role="region" aria-label="Cost of each engine"><table class="costs" id="a-costs"><thead><tr><th scope="col">Engine</th>
        <th scope="col" class="num">Predicted cycles</th><th scope="col" class="num">Cost</th><th scope="col"><span class="vh">Cost, as a bar on a logarithmic scale</span></th><th scope="col">Why</th></tr></thead><tbody></tbody></table></div>
      <p class="asum" id="a-sum"></p>
      <figure class="aroof asweep"><figcaption class="cap-top"><b>Where each engine wins.</b> The same job at every size, other settings
        unchanged; bytes moved are worked out for each size. The strip along the bottom is the engine the scheduler picks.</figcaption>
        <svg id="a-sweep" viewBox="0 0 640 340" role="img" aria-labelledby="a-cross"></svg><p id="a-cross" class="across"></p></figure>
      <figure class="aroof"><svg id="a-roof" viewBox="0 0 640 300" role="img" aria-label="Roofline of each engine; the table above gives the same comparison as text"></svg>
        <figcaption>Each line is one engine's ceiling: it climbs while the engine waits for data, then flattens at the engine's peak speed.
        The upright line is this job. Both axes double at each step.</figcaption></figure>
    </div>
  </div>
  <script type="application/json" id="a-data">{data}</script>
</section>"""


CSS = r"""
.vh{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}
.apre{display:flex;flex-wrap:wrap;gap:var(--sp-2);margin:var(--sp-4) 0}
.apre button{font:600 var(--fs-2) var(--sans);min-height:44px;padding:0 16px;border:0;border-radius:999px;background:var(--raised);color:var(--ink);cursor:pointer}
.apre button:hover{background:var(--line)}
.agrid{display:grid;gap:var(--sp-5);grid-template-columns:minmax(0,340px) minmax(0,1fr);align-items:start}
.aform{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:var(--sp-3);background:var(--surface);border-radius:var(--r);padding:var(--sp-4)}
.af{grid-column:span 2;min-width:0}.af.wide,.aform .wide,.aseg{grid-column:1/-1}
.af:has(#a-lat),.af:has(#a-pwr){grid-column:span 3}
.af label,.aseg legend{display:block;font-size:var(--fs-1);font-weight:650;color:var(--ink2);margin-bottom:4px;padding:0}
.af input,.af select,.astate input{width:100%;box-sizing:border-box;min-height:44px;font:500 var(--fs-2) var(--sans);color:var(--ink);background:var(--raised);border:1px solid var(--line);border-radius:10px;padding:0 10px}
.af small{display:block;color:var(--ink2);font-size:var(--fs-1);margin-top:4px}
.af.off{opacity:.45}
.aseg{border:0;margin:0;padding:0;display:grid;gap:6px}
.aseg label{display:flex;align-items:center;gap:8px;min-height:32px;font-size:var(--fs-2)}.aseg input{accent-color:var(--control);width:18px;height:18px}
.astate{display:grid;grid-template-columns:auto 1fr 1fr;gap:6px 8px;align-items:center;font-size:var(--fs-1)}
.averdict{font-size:var(--fs-4);font-weight:650;line-height:1.35;margin:0 0 var(--sp-3);text-wrap:balance}
.averdict.no{color:var(--danger)}
#a-costs td:nth-child(4){width:24%;min-width:90px}#a-costs .bar{height:10px;background:var(--line)}#a-costs .win .bar{background:var(--control)}
#a-costs tbody tr.out td{color:var(--ink2)}#a-costs small{display:block;font-weight:400;color:var(--ink2)}
.asum{color:var(--ink2);font-size:var(--fs-2);margin-top:var(--sp-3)}#a-costs .phone{display:none}
.aroof{margin:var(--sp-4) 0 0;background:var(--surface);border-radius:var(--r);padding:var(--sp-4)}
.aroof svg{display:block;width:100%;height:auto;font-family:var(--sans)}.aroof figcaption{font-size:var(--fs-1);color:var(--ink2);margin-top:var(--sp-2)}
.aroof .gr{stroke:var(--line);stroke-width:1}.aroof .ln{fill:none;stroke:var(--ink2);stroke-width:1.5;opacity:.55}.aroof .ln.x{stroke-dasharray:3 5;opacity:.35}
.aroof .ln.w{stroke:var(--control);stroke-width:3.5;opacity:1}.aroof .job{stroke:var(--ink);stroke-width:1.5}
.aroof text{fill:var(--ink2);font-size:13px}.aroof text.w{fill:var(--ink);font-weight:700}.aroof circle{fill:var(--surface);stroke:var(--ink2);stroke-width:2}
.aroof circle.w{fill:var(--control);stroke:var(--control)}
.asweep .cap-top{margin:0 0 var(--sp-2);color:var(--ink2)}.asweep .cap-top b{color:var(--ink)}.across{margin:var(--sp-2) 0 0;font-size:var(--fs-2)}
.asweep .sw{fill:none;stroke-width:2.25;stroke-linejoin:round}.asweep .now{stroke:var(--ink);stroke-width:1.5;stroke-dasharray:4 4}
.asweep .e0{stroke:var(--ink2);fill:var(--ink2)}.asweep .e1{stroke:var(--signal);fill:var(--signal)}.asweep .e2{stroke:var(--compute);fill:var(--compute)}
.asweep .e3{stroke:var(--memory);fill:var(--memory)}.asweep .e4{stroke:var(--secure);fill:var(--secure)}.asweep .e5{stroke:var(--control);fill:var(--control)}
.asweep path.sw{fill:none}.asweep rect{stroke:none}.asweep text.lab{stroke:none;font-weight:650}.asweep text.in{fill:var(--surface);stroke:none;font-weight:700;font-size:12px}
@media (max-width:900px){.agrid{grid-template-columns:minmax(0,1fr)}}
@media (max-width:599px){.aroof{padding:var(--sp-3)}.aroof text{font-size:15px}#a-costs thead th{white-space:normal}#a-costs .phone{display:block}#a-costs :is(th,td):nth-child(n+4){display:none}}
"""

JS = r"""
(()=>{const host=document.getElementById('a-data');if(!host)return;
""" + MODEL_JS + r"""
const D=JSON.parse(host.textContent),$a=i=>document.getElementById('a-'+i),N=D.names;
const fmt=v=>v.toLocaleString('en-US'),SZ=[1,2,4,2,4,4];let own=false,tgt='chip';
const USES=[['m'],['m'],['m'],['m','n','k'],['m','n','k'],['n'],['n'],[],[]];
const HINT=['the input array','two inputs and one result','the input array','both inputs and the result','input, kernel and result','the points, read and written back','the coefficients, read and written back','the message itself','the message itself'];
const val=(i,hi)=>{const v=Math.floor(+$a(i).value);return Number.isFinite(v)?Math.max(0,Math.min(hi,v)):0};
function autoBytes(){const o=+$a('op').value,s=SZ[+$a('dt').value],m=val('m',65535),n=val('n',65535),k=val('k',65535);
  if(own||o>6)return;const b=[m*s,3*m*s,m*s,(m*k+k*n+m*n)*s,(m*k+k*n+m*n)*s,2*n*s,2*n*s][o];$a('bytes').value=Math.min(b,16777215)}
function setTarget(){const T=D.t[tgt],p=$a('pol');p.innerHTML='';(T.pol||[['Cheapest engine',-1]]).forEach(([n,s])=>{const o=document.createElement('option');o.value=s;o.textContent=n;p.append(o)});
  document.getElementById('af-pol').hidden=!T.pol;const st=$a('state');
  st.innerHTML='<span></span><b>Queue</b><b>Calibration</b>'+T.rows.map((r,e)=>`<span>${N[e]}</span><input type="number" min="0" max="${T.qmax}" value="0" data-q="${e}" aria-label="${N[e]} jobs waiting"><input type="number" min="4" max="255" value="64" data-k="${e}" aria-label="${N[e]} calibration factor">`).join('')}
const st=(a,e,lo,hi,d)=>{const x=document.querySelector(`#a-state [data-${a}="${e}"]`),v=x.value===''?d:Math.floor(+x.value);return Math.max(lo,Math.min(hi,v))};
function draw(){autoBytes();const T=D.t[tgt],op=+$a('op').value,u=USES[op];
  ['m','n','k'].forEach(i=>{const off=!u.includes(i);document.getElementById('af-'+i).classList.toggle('off',off);$a(i).disabled=off});
  $a('bh').textContent=own?'Your number. Pick an example to have it worked out again.':op>6?'Cost follows the message length.':`Worked out as ${HINT[op]}. Type over it to change it.`;
  const wd={op,dt:+$a('dt').value,lat:+$a('lat').value,pwr:+$a('pwr').value,m:val('m',65535),n:val('n',65535),k:val('k',65535),bytes:val('bytes',16777215)};
  const pol=+$a('pol').value,elig=pol<0?(1<<T.rows.length)-1:pol<T.rows.length?1<<pol:0;
  const r=momAsk({wd,rows:T.rows,k:T.rows.map((_,e)=>st('k',e,4,255,64)),q:T.rows.map((_,e)=>st('q',e,0,T.qmax,0)),elig,glob:D.glob,qmax:T.qmax});
  const v=$a('verdict'),opn=$a('op').selectedOptions[0].textContent,dtn=$a('dt').selectedOptions[0].textContent;v.classList.toggle('no',!r.any);
  v.textContent=r.any?(r.sel<0?'It waits. Every engine that could run this job has a full queue; it is sent when one finishes a job.':
      r.snd<0?`${N[r.sel]} gets it: the only engine ${pol>=0?'this policy allows':r.lanes.filter(l=>l.may).length>1?'with room in its queue':'that can run this job here'}.`:
      r.margin===0?`${N[r.sel]} gets it on a tie with ${N[r.snd]}: the lower slot number wins.`:
      `${N[r.sel]} gets it: cost ${fmt(r.lanes[r.sel].cost)}, against ${fmt(r.lanes[r.snd].cost)} for ${N[r.snd]}.`)
    :pol>=0?`Refused. ${N[pol]} was the only engine allowed, and it ${pol<T.rows.length?'cannot run this job':'is not on this target'}. The job is never moved to another engine.`
    :'Refused. No engine here can run this operation on this data type, so the host gets an "unsupported" error.';
  const mx=Math.log2(2+Math.max(1,...r.lanes.filter(l=>l.ok).map(l=>l.cost)));
  $a('costs').tBodies[0].innerHTML=r.lanes.map((l,e)=>{const win=e===r.sel,row=T.rows[e];
    const why=!l.capable?(!(row.op>>wd.op&1)?'cannot run this operation':'cannot take this data type'):!l.may?'not allowed by the engine policy':!l.ok?'its queue is full':
      (l.bwb<row.pk?'limited by its memory':'limited by its own speed')+(win?', cheapest':'');
    return `<tr class="${win?'win':l.ok?'':'out'}"><th scope="row">${N[e]}${tgt==='chip'&&!T.real[e]?'<small>latency model</small>':''}<small class="phone">${why}</small></th><td class="num">${l.ok?fmt(l.tpred):'–'}</td><td class="num">${l.ok?fmt(l.cost):'–'}</td>`+
      `<td>${l.ok?`<span class="bar" style="width:${(100*Math.log2(2+l.cost)/mx).toFixed(1)}%"></span>`:''}</td><td class="why">${why}</td></tr>`}).join('');
  const w=r.sel>=0?r.lanes[r.sel]:null;
  $a('sum').textContent=w?`${N[r.sel]}: ${fmt(w.comp)} cycles of work + ${fmt(w.setup)} setup + ${fmt(w.move)} moving data + ${st('q',r.sel,0,T.qmax,0)} queued = ${fmt(w.tpred)} predicted`+
    `${w.cal===w.tpred?'':`, ${fmt(w.cal)} after calibration`}. ${w.energy?`Energy adds ${fmt(w.energy)}, so the cost is ${fmt(w.cost)}.`:`Energy adds nothing here, so the cost is ${fmt(w.cost)}.`}`:'';
  roof(T,r);sweep(T,wd,r)}
function roof(T,r){const nar=innerWidth<600,W=nar?360:640,X0=nar?44:56,X1=W-(nar?104:100),Y0=250,Y1=20,lo=Math.min(-6,r.lg_i-1),hi=Math.max(8,r.lg_i+1);
  const x=i=>X0+(i-lo)/(hi-lo)*(X1-X0),y=p=>Y0-p/8*(Y0-Y1),pw=p=>p<0?'1/'+2**-p:String(2**p);let s='';
  for(let p=0;p<=8;p+=2)s+=`<line class="gr" x1="${X0}" x2="${X1}" y1="${y(p)}" y2="${y(p)}"/><text x="${X0-8}" y="${y(p)+5}" text-anchor="end">${2**p}</text>`;
  const step=Math.max(2,Math.ceil((hi-lo)/(nar?3.5:7)));for(let i=Math.ceil(lo/step)*step;i<=hi;i+=step)s+=`<text x="${x(i)}" y="${Y0+20}" text-anchor="middle">${pw(i)}</text>`;
  s+=`<text x="${(X0+X1)/2}" y="${Y0+42}" text-anchor="middle">operations per byte moved</text><text x="${X0}" y="12">operations per cycle</text>`;
  const at=(R,i)=>Math.min(R.pk,Math.max(0,i+R.bw)),ends={};
  const order=T.rows.map((_,e)=>e).sort((a,b)=>(a===r.sel)-(b===r.sel));
  order.forEach(e=>{const R=T.rows[e],c=e===r.sel?'w':r.lanes[e].ok?'':'x',ks=[lo,-R.bw,R.pk-R.bw,hi].filter(i=>i>=lo&&i<=hi).sort((a,b)=>a-b);
    s+=`<polyline class="ln ${c}" points="${ks.map(i=>x(i).toFixed(1)+','+y(at(R,i)).toFixed(1)).join(' ')}"/>`;(ends[at(R,hi)]??=[]).push(e)});
  s+=`<line class="job" x1="${x(r.lg_i)}" x2="${x(r.lg_i)}" y1="${Y1}" y2="${Y0}"/>`;
  order.forEach(e=>{if(r.lanes[e].ok)s+=`<circle class="${e===r.sel?'w':''}" r="${e===r.sel?7:5}" cx="${x(r.lg_i)}" cy="${y(at(T.rows[e],r.lg_i))}"/>`});
  for(const p in ends)s+=`<text class="${ends[p].includes(r.sel)?'w':''}" x="${X1+10}" y="${y(+p)+5}">${ends[p].sort().map(e=>N[e]).join(', ')}</text>`;
  $a('roof').setAttribute('viewBox',`0 0 ${W} 300`);$a('roof').innerHTML=s}
// the same job at every size: which engine the scheduler picks, and where that changes
const SPAN=[[1,65535,'array length'],[1,65535,'array length'],[1,65535,'array length'],[1,256,'matrix size n, for n × n × n'],[1,256,'size n, for n × n × n'],
  [2,65535,'points'],[2,65535,'coefficients'],[16,(1<<24)-1,'message bytes'],[16,(1<<24)-1,'message bytes']];
function sweep(T,wd,r){const nar=innerWidth<600,W=nar?360:640,X0=nar?46:60,X1=W-(nar?78:96),Y0=256,Y1=16,[a,b,xl]=SPAN[wd.op],sz=SZ[wd.dt],u=USES[wd.op];
  const pol=+$a('pol').value,elig=pol<0?(1<<T.rows.length)-1:pol<T.rows.length?1<<pol:0,k=T.rows.map((_,e)=>st('k',e,4,255,64)),q=T.rows.map((_,e)=>st('q',e,0,T.qmax,0));
  const pts=[];for(let i=0;i<=72;i++){const v=Math.round(a*(b/a)**(i/72));if(pts.length&&pts.at(-1).v===v)continue;
    const j={...wd};u.forEach(d=>j[d]=v);
    j.bytes=Math.min(16777215,wd.op>6?v:[v*sz,3*v*sz,v*sz,3*v*v*sz,3*v*v*sz,2*v*sz,2*v*sz][wd.op]);
    pts.push({v,r:momAsk({wd:j,rows:T.rows,k,q,elig,glob:D.glob,qmax:T.qmax})})}
  const on=T.rows.map((_,e)=>pts.some(p=>p.r.lanes[e].ok)),cs=pts.flatMap(p=>p.r.lanes.filter(l=>l.ok).map(l=>l.cost));
  const svg=$a('sweep');svg.setAttribute('viewBox',`0 0 ${W} 340`);
  if(!cs.length){svg.innerHTML='';$a('cross').textContent='No engine can run this job at any size.';return}
  const lo=Math.floor(Math.log10(Math.max(1,Math.min(...cs)))),hi=Math.ceil(Math.log10(Math.max(...cs)+1)),L=Math.log;
  const x=v=>X0+(L(v)-L(a))/(L(b)-L(a))*(X1-X0),y=c=>Y0-(Math.log10(Math.max(c,1))-lo)/Math.max(1,hi-lo)*(Y0-Y1);
  const kf=n=>n>=1e6?n/1e6+'M':n>=1e3?n/1e3+'k':String(n);let s='';
  for(let p=lo;p<=hi;p++)s+=`<line class="gr" x1="${X0}" x2="${X1}" y1="${y(10**p)}" y2="${y(10**p)}"/><text x="${X0-8}" y="${y(10**p)+5}" text-anchor="end">${kf(10**p)}</text>`;
  for(let p=Math.ceil(Math.log2(a));p<=Math.log2(b);p+=nar?(b>4096?8:4):(b>4096?4:2))s+=`<text x="${x(2**p)}" y="${Y0+54}" text-anchor="middle">${fmt(2**p)}</text>`;
  s+=`<text x="${(X0+X1)/2}" y="${Y0+78}" text-anchor="middle">${xl}</text><text x="${X0}" y="10">cost (log scale)</text>`;
  const ends=[];T.rows.forEach((_,e)=>{if(!on[e])return;let d='',pen=false;
    pts.forEach(p=>{const l=p.r.lanes[e];if(!l.ok){pen=false;return}d+=(pen?'L':'M')+x(p.v).toFixed(1)+','+y(l.cost).toFixed(1);pen=true});
    s+=`<path class="sw e${e}" d="${d}"/>`;const last=[...pts].reverse().find(p=>p.r.lanes[e].ok);ends.push({e,y:y(last.r.lanes[e].cost)})});
  ends.sort((p,q)=>p.y-q.y).forEach((p,i,A)=>{if(i&&p.y-A[i-1].y<15)p.y=A[i-1].y+15});
  ends.forEach(p=>s+=`<text class="lab e${p.e}" x="${X1+8}" y="${p.y+5}">${N[p.e]}</text>`);
  // the winner strip, one run per engine
  const runs=[];pts.forEach((p,i)=>{const w=p.r.sel;if(runs.length&&runs.at(-1).w===w)runs.at(-1).j=i;else runs.push({w,i,j:i})});
  const mid=i=>i<=0?X0:i>=pts.length-1?X1:(x(pts[i].v)+x(pts[i+1].v))/2,midL=i=>i<=0?X0:(x(pts[i-1].v)+x(pts[i].v))/2;
  runs.forEach(R=>{const x0=midL(R.i),x1=mid(R.j);if(R.w<0){s+=`<rect x="${x0}" y="${Y0+12}" width="${x1-x0}" height="22" class="gr" fill="none"/>`;return}
    s+=`<rect class="e${R.w}" x="${x0}" y="${Y0+12}" width="${Math.max(1,x1-x0)}" height="22" rx="3"/>`;
    if(x1-x0>N[R.w].length*8+8)s+=`<text class="in" x="${(x0+x1)/2}" y="${Y0+27}" text-anchor="middle">${N[R.w]}</text>`});
  const cur=u.length?Math.round(Math.cbrt(u.reduce((m,d)=>m*Math.max(1,wd[d]),1)**(3/u.length))):Math.max(1,wd.bytes);
  if(cur>=a&&cur<=b)s+=`<line class="now" x1="${x(cur)}" x2="${x(cur)}" y1="${Y1}" y2="${Y0+38}"/>`;
  svg.innerHTML=s;
  const say=runs.map(R=>{const f=pts[R.i].v,t=pts[R.j].v,who=R.w<0?'no engine':N[R.w];return f===t?`${who} at ${fmt(f)}`:`${who} from ${fmt(f)} to ${fmt(t)}`});
  $a('cross').textContent=(runs.length>1?'The pick changes with size: ':'One engine at every size: ')+say.join('; ')+'.'+(runs.length>3?' The pick flips back and forth because the scheduler rounds each size down to a power of two before it compares, so costs rise in steps, not smoothly.':'')}
function preset(p){own=false;[['op',p[1]],['dt',p[2]],['m',p[3]],['n',p[4]],['k',p[5]]].forEach(([i,v])=>$a(i).value=v);if(p[1]>6)$a('bytes').value=p[3];$a('pol').value='-1';draw()}
D.presets.forEach(p=>{const b=document.createElement('button');b.type='button';b.textContent=p[0];b.onclick=()=>preset(p);document.querySelector('.apre').append(b)});
$a('lat').value='1';$a('pwr').value='1';setTarget();
$a('form').addEventListener('input',ev=>{if(ev.target.id==='a-bytes')own=true;if(ev.target.name==='a-t'){tgt=ev.target.value;setTarget()}draw()});
preset(D.presets[0]);
matchMedia('(max-width:599px)').addEventListener('change',draw);
})();
"""
