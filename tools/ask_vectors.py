#!/usr/bin/env python3
"""Evidence for the page's "Ask the scheduler" calculator.

  python3 tools/ask_vectors.py            record: run the scheduler's cost RTL in Icarus on random jobs and
                                          write docs/atlas/ask_vectors.json (needs sv2v and iverilog)
  python3 tools/ask_vectors.py --check    compare the page's JavaScript with that record, and with every
                                          engine cost in the recorded tile traces (needs node)
  python3 tools/ask_vectors.py --mutate   break the JavaScript on purpose; every break must be caught

Half the recorded jobs use random engine rows, so the arithmetic is checked for
any row, not only today's. The rows the page uses are read from the RTL by
tools/atlas_ask.py. `gen_site.py --check` (make site-check) runs --check.
"""
import hashlib
import json
import os
import pathlib
import random
import re
import shutil
import subprocess
import sys
import tempfile

import atlas_ask as K

ROOT = K.ROOT
OUT = ROOT / "docs/atlas/ask_vectors.json"
RTL = ["mom_pkg", "mom_features", "mom_cost_engine", "mom_select"]
N = 1000


def rtl_hash():
    h = hashlib.sha256()
    for m in RTL:
        h.update((ROOT / f"mom/rtl/{m}.sv").read_bytes())
    return h.hexdigest()


def jobs():
    rnd = random.Random(130)
    rows = [K.pack(r) for r in K.rom_rows()]
    edge = [0, 1, 2, 3, 4, 7, 8, 15, 16, 255, 256, 65535]
    for i in range(N):
        dim = [rnd.choice(edge) if rnd.random() < .3 else rnd.getrandbits(rnd.randint(1, 16)) for _ in range(3)]
        nbytes = rnd.choice([0, 1, (1 << 24) - 1]) if rnd.random() < .1 else rnd.getrandbits(rnd.randint(1, 24))
        wd = 0
        for v, w in ((rnd.randrange(9), 4), (rnd.randrange(6), 3), (rnd.randrange(4), 2), (rnd.randrange(4), 2),
                     (dim[0], 16), (dim[1], 16), (dim[2], 16), (nbytes, 24), (0, 45)):
            wd = wd << w | v
        if i % 2:
            r, glob, k, q = [rnd.getrandbits(43) for _ in range(6)], rnd.getrandbits(12), \
                [rnd.randint(0, 255) for _ in range(6)], [rnd.randint(0, 255) for _ in range(6)]
        else:
            r, glob, k, q = rows, K.global_reset(), [rnd.choice([64, 64, rnd.randint(4, 255)]) for _ in range(6)], \
                [rnd.choice([0, 0, rnd.randint(0, 8)]) for _ in range(6)]
        yield {"wd": f"{wd:032x}", "elig": rnd.choice([0x3F, 0x1F, 1 << rnd.randrange(6), rnd.randint(1, 63)]),
               "glob": glob, "rows": [f"{x:x}" for x in r], "k": k, "q": q}


def record():
    js = list(jobs())
    base = ROOT / "build"                        # on disk, not in /tmp
    base.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=base) as d:
        d = pathlib.Path(d)
        (d / "v.txt").write_text("".join(
            f"{j['wd']} {j['elig']:x} {j['glob']:x} " + " ".join(f"{r} {k:x} {q:x}" for r, k, q in zip(j["rows"], j["k"], j["q"])) + "\n"
            for j in js))
        v = subprocess.run(["sv2v"] + [str(ROOT / f"mom/rtl/{m}.sv") for m in RTL] + [str(ROOT / "tools/tb_ask_vectors.sv")],
                           capture_output=True, text=True, check=True).stdout
        (d / "t.v").write_text(v)
        subprocess.run(["iverilog", "-g2012", "-s", "tb_ask_vectors", "-o", str(d / "t"), str(d / "t.v")], check=True)
        log = subprocess.run(["bash", str(ROOT / "scripts/runsim.sh"), "--expect", "^END", "--show", "^(V|END)", "--",
                              "vvp", "-n", str(d / "t"), f"+vec={d / 'v.txt'}"], capture_output=True, text=True,
                             env={**os.environ, "TMPDIR": str(d)})
    lines = [x for x in log.stdout.splitlines() if x.startswith("V ")]
    if log.returncode or len(lines) != len(js) or f"END {len(js)}" not in log.stdout:
        raise SystemExit(f"ask_vectors: the RTL run failed (exit {log.returncode}, {len(lines)} of {len(js)} answers)\n"
                         + log.stdout[-600:] + log.stderr[-600:])
    for j, line in zip(js, lines):
        if "x" in line.lower():
            raise SystemExit("ask_vectors: an unknown value in the RTL's answer: " + line)
        a = [int(x) for x in line.split()[1:]]
        j["out"] = {"lg_w": a[0], "lg_i": a[1], "any": a[2], "sel": a[3], "margin": a[4],
                    "lanes": [a[5 + 3 * e:8 + 3 * e] for e in range(6)]}
    OUT.write_text(json.dumps({"_comment": "The scheduler's cost RTL in Icarus on random jobs, by tools/ask_vectors.py. lanes: [capable, t_pred, cost].",
                               "rtl": [f"mom/rtl/{m}.sv" for m in RTL], "rtl_sha256": rtl_hash(), "jobs": js}, separators=(",", ":")) + "\n")
    print(f"ask_vectors: recorded {len(js)} jobs from the RTL in {OUT.relative_to(ROOT)}")


HARNESS = r"""
const fs=require('fs'),D=JSON.parse(fs.readFileSync(0,'utf8'));
let bad=[],lanes=0;const need=(ok,what)=>{if(!ok&&bad.length<5)bad.push(what)};
for(const [i,j] of D.vec.jobs.entries()){
  const o=j.out,r=momAsk({wd:momUnpack(j.wd),rows:j.rows.map(momRow),k:j.k,q:j.q,elig:j.elig,glob:j.glob});
  need(r.lg_w===o.lg_w&&r.lg_i===o.lg_i,`job ${i}: features ${r.lg_w},${r.lg_i} but the RTL has ${o.lg_w},${o.lg_i}`);
  need(r.any===!!o.any,`job ${i}: any engine ${r.any} but the RTL has ${o.any}`);
  if(o.any)need(r.sel===o.sel&&r.margin===o.margin,`job ${i}: engine ${r.sel} margin ${r.margin} but the RTL has ${o.sel}, ${o.margin}`);
  o.lanes.forEach((l,e)=>{lanes++;const x=r.lanes[e];need(+x.capable===l[0]&&x.tpred===l[1]&&x.cost===l[2],`job ${i} engine ${e}: ${+x.capable},${x.tpred},${x.cost} but the RTL has ${l}`)})}
let tl=0;
for(const t of D.traces){const r=momAsk(t.job);t.lanes.forEach(l=>{tl++;const x=r.lanes[l.eng];
  need(x.tpred===l.tpred&&x.cost===l.cost&&+x.capable===l.capable,`${t.id} cycle ${l.c} ${l.name}: ${x.tpred},${x.cost} but the trace has ${l.tpred},${l.cost}`)});
  need(r.sel===(t.sel??-1),`${t.id}: engine ${r.sel} but the trace has ${t.sel}`)}
console.log(JSON.stringify({bad,lanes,traceLanes:tl,jobs:D.vec.jobs.length,decisions:D.traces.length}));
"""


def traces():
    """Every decision in the recorded tile traces, as calculator input plus what the hardware answered."""
    out = []
    rows = K.rom_rows()[:5]
    for f in sorted((ROOT / "docs/atlas/traces").glob("*.json")):
        t = json.loads(f.read_text())
        wd, lanes = None, []
        for e in t.get("events", []):
            if e["k"] == "desc":
                wd, lanes = e["wd"], []
            elif e["k"] == "lane" and wd:
                lanes.append(e)
            elif e["k"] == "select" and wd and len(lanes) == 5:
                out.append({"id": f.stem, "lanes": lanes, "sel": e["eng"] if e["ok"] else None,
                            "job": {"wdhex": wd, "rows": rows, "k": [x["kf"] for x in lanes], "q": [x["qd"] for x in lanes],
                                    "elig": 31, "glob": K.global_reset(), "qmax": K.qmax(K.TILE_TOP)}})
                wd = None
    return out


def run(js):
    if not shutil.which("node"):
        raise SystemExit("ask_vectors: node is needed to check the calculator")
    vec = json.loads(OUT.read_text())
    tr = traces()
    src = js + "\nconst _u=momAsk;momAsk=j=>_u(j.wdhex?{...j,wd:momUnpack(j.wdhex)}:j);" + HARNESS
    r = subprocess.run(["node", "-e", src.replace("function momAsk", "var momAsk=function")], input=json.dumps({"vec": vec, "traces": tr}),
                       capture_output=True, text=True)
    if r.returncode:
        return {"bad": ["the calculator does not run: " + r.stderr.strip()[-300:]]}
    return json.loads(r.stdout)


def check():
    """For gen_site.py --check. Returns a one-line summary or raises SystemExit."""
    if not OUT.exists():
        raise SystemExit("ask_vectors: docs/atlas/ask_vectors.json is missing; run python3 tools/ask_vectors.py")
    if json.loads(OUT.read_text())["rtl_sha256"] != rtl_hash():
        raise SystemExit("ask_vectors: the cost RTL changed since the calculator was checked; run python3 tools/ask_vectors.py")
    r = run(K.MODEL_JS)
    if r["bad"]:
        raise SystemExit("ask_vectors: the page's calculator disagrees with the hardware:\n  " + "\n  ".join(r["bad"]))
    if r["jobs"] < N or r["decisions"] < 20:
        raise SystemExit(f"ask_vectors: too little evidence ({r['jobs']} jobs, {r['decisions']} recorded decisions)")
    return (f"ask_vectors: calculator equals the RTL on {r['jobs']:,} jobs ({r['lanes']:,} engine costs) and on "
            f"{r['decisions']} recorded tile decisions ({r['traceLanes']} engine costs)")


MUTANTS = [
    ("setup not scaled by the latency hint", "const ss=wd.lat===3?2n:wd.lat===2?1n:0n;", "const ss=0n;"),
    ("memory bound ignored", "const att=bwb<row.pk?bwb:row.pk;", "const att=row.pk;"),
    ("queue depth dropped", "+(big(wd.bytes)>>bw)+big(q)", "+(big(wd.bytes)>>bw)"),
    ("calibration unity 128, not 64", "KS=6n;", "KS=7n;"),
    ("energy ignored", "const J=cal+en;", "const J=cal;"),
    ("data-type mask ignored", "(row.dt>>wd.dt&1)&&(row.op>>wd.op&1)", "(row.op>>wd.op&1)"),
    ("operation mask ignored", "(row.dt>>wd.dt&1)&&(row.op>>wd.op&1)", "(row.dt>>wd.dt&1)"),
    ("ties go to the higher slot", "l.cost<lanes[sel].cost", "l.cost<=lanes[sel].cost"),
    ("eligibility ignored", "l.may=l.capable&&!!(elig>>e&1)", "l.may=l.capable"),
    ("a full queue still takes work", "l.may&&!(q[e]>=qmax)", "l.may"),
    ("matrix work loses its factor of two", "lg(m)+lg(n)+lg(kk)+1", "lg(m)+lg(n)+lg(kk)"),
    # dropping comp's own clamp (lt>31) changes no answer: the total is clamped on the next line. So break that one
    ("predicted total not saturated", "if(tp>SAT)tp=SAT;", ""),
    ("energy not saturated", "if(en>>32n)en=SAT;", "en&=0xFFFFFFFFn;"),
]


def mutate():
    alive = []
    for name, a, b in MUTANTS:
        if K.MODEL_JS.count(a) != 1:
            raise SystemExit(f"ask_vectors: mutation '{name}' no longer applies")
        r = run(K.MODEL_JS.replace(a, b))
        print(f"  {'caught' if r['bad'] else 'SURVIVED'}: {name}")
        if not r["bad"]:
            alive.append(name)
    if alive:
        raise SystemExit(f"FAIL ask_vectors: {len(alive)} of {len(MUTANTS)} breaks survived")
    print(f"PASS ask_vectors: all {len(MUTANTS)} breaks caught")


if __name__ == "__main__":
    if "--check" in sys.argv:
        print(check())
    elif "--mutate" in sys.argv:
        print(check()); mutate()
    else:
        record()
        print(check())
