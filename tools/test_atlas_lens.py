"""Tests for the atlas's four-view lens (tools/atlas_lens.py, docs/atlas/lens.json).

Each view is checked on its own and against the others, with models written here, not taken from the tool:
  state machine  shape, reset, order of engines, and the start condition, against the RTL's own condition and
                 against every recorded trace (the sequence of idx while eval_busy is high);
  gates          the netlist logic, evaluated cell by cell from the Liberty functions, computes the same next
                 state as the state machine for every busy state, whatever the boundary inputs are;
  transistors    every combinational cell's transistors, simulated as switches, compute its Liberty function
                 for every input combination; every cell is static CMOS (as many P as N devices);
  layout         every cell has diffusion, poly, contacts and interconnect, and the poly crosses diffusion;
  links          every transition names a line of the RTL block whose text is a branch, and every register,
                 gate and cell type the page links to exists in the other views.
Run: python3 -m pytest tools/test_atlas_lens.py -q
"""
import itertools, json, pathlib, random, re

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
L = json.loads((ROOT / "docs/atlas/lens.json").read_text())
F, G, C = L["fsm"], L["gates"], L["cells"]
ST = {s["id"]: s for s in F["states"]}
OUT = {}
for e in F["edges"]:
    for i in e["inputs"]:
        OUT[(e["from"], i)] = e["to"]


# ------------------------------------------------------------------------------- a Liberty function model
def parse(expr):
    """A Liberty boolean function as a Python callable of {pin: 0/1}. Grammar: | ^ & (or space), ! prefix, ' postfix."""
    toks = re.findall(r"[A-Za-z_][A-Za-z0-9_]*|[()!&|^'+*]|[01]", expr)
    pos = 0

    def peek():
        return toks[pos] if pos < len(toks) else None

    def take():
        nonlocal pos
        pos += 1
        return toks[pos - 1]

    def p_or():
        a = p_xor()
        while peek() in ("|", "+"):
            take(); b = p_xor(); a = (lambda x, y: lambda v: x(v) | y(v))(a, b)
        return a

    def p_xor():
        a = p_and()
        while peek() == "^":
            take(); b = p_and(); a = (lambda x, y: lambda v: x(v) ^ y(v))(a, b)
        return a

    def p_and():
        a = p_un()
        while peek() is not None and (peek() in ("&", "*") or peek() == "(" or peek() == "!" or re.match(r"[A-Za-z_01]", peek())):
            if peek() in ("&", "*"):
                take()
            b = p_un(); a = (lambda x, y: lambda v: x(v) & y(v))(a, b)
        return a

    def p_un():
        if peek() == "!":
            take(); a = p_un(); r = (lambda x: lambda v: 1 - x(v))(a)
        elif peek() == "(":
            take(); r = p_or(); assert take() == ")"
        else:
            t = take()
            r = (lambda k: lambda v: int(k)) (t) if t in ("0", "1") else (lambda k: lambda v: v[k])(t)
        while peek() == "'":
            take(); r = (lambda x: lambda v: 1 - x(v))(r)
        return r
    f = p_or()
    assert pos == len(toks), expr
    return f


def inputs_of(cell):
    c = C[cell]
    return sorted(p for p, d in c["pins"].items() if d == "input" and p not in ("VPWR", "VGND", "VPB", "VNB"))


def outputs_of(cell):
    c = C[cell]
    return sorted(p for p, d in c["pins"].items() if d == "output")


# ------------------------------------------------------------------------------------------------ state machine
def test_reset_is_idle():
    s = ST[F["reset"]]
    assert (s["eval_busy"], s["idx"], s["phase"]) == (0, 0, 0) and s["name"] == "IDLE"


def test_state_count_is_idle_plus_two_per_engine():
    assert len(F["states"]) == 1 + 2 * F["neng"]


def test_every_state_reachable_and_unique():
    ids = [s["id"] for s in F["states"]]
    assert len(ids) == len(set(ids))
    seen, todo = {F["reset"]}, [F["reset"]]
    while todo:
        a = todo.pop()
        for i in range(8):
            b = OUT[(a, i)]
            if b not in seen:
                seen.add(b); todo.append(b)
    assert seen == set(ids)


def test_complete_and_deterministic():
    for s in F["states"]:
        for i in range(8):
            assert (s["id"], i) in OUT, (s["id"], i)
    n = sum(len(e["inputs"]) for e in F["edges"])
    assert n == 8 * len(F["states"])


@pytest.mark.parametrize("i", range(8))
def test_idle_starts_exactly_on_the_rtl_condition(i):
    f_valid, c_valid, c_ready = i >> 2 & 1, i >> 1 & 1, i & 1
    start = f_valid and (not c_valid or c_ready)
    assert OUT[(F["reset"], i)] == ("s100" if start else "s000")


def test_busy_states_ignore_inputs():
    for s in F["states"]:
        if s["eval_busy"]:
            assert len({OUT[(s["id"], i)] for i in range(8)}) == 1


def test_walk_visits_engines_in_order_two_cycles_each():
    s, seq = OUT[(F["reset"], 0b100)], []
    while ST[s]["eval_busy"]:
        seq.append((ST[s]["idx"], ST[s]["phase"]))
        s = OUT[(s, 0)]
    assert seq == [(e, p) for e in range(F["neng"]) for p in (0, 1)]
    assert s == F["reset"]


def test_state_names_follow_engines():
    names = [s["engine"] for s in F["states"] if s["eval_busy"] and s["phase"] == 0]
    assert names == ["CPU", "SIMD", "TPU", "NTT", "CRYPTO"][:F["neng"]]


def test_unreachable_index_values_absent():
    assert all(s["idx"] < F["neng"] for s in F["states"])


def test_every_edge_names_a_branch_line_of_the_block():
    first, n = L["rtl"]["first"], len(L["rtl"]["lines"])
    for e in F["edges"]:
        assert e["line"] is not None and first <= e["line"] < first + n
        text = L["rtl"]["lines"][e["line"] - first]
        assert re.search(r"\b(if|else)\b", text) and text.strip() == e["branch"]


def test_branch_lines_match_their_meaning():
    for e in F["edges"]:
        a, b = ST[e["from"]], ST[e["to"]]
        t = e["branch"]
        if not a["eval_busy"] and b["eval_busy"]:
            assert "f_valid" in t
        elif a["eval_busy"] and not b["eval_busy"]:
            assert "last" in t
        elif a["eval_busy"] and a["phase"] == 1:
            assert "phase" in t
        elif a["eval_busy"]:
            assert t.startswith("end else begin") or "else" in t


# --------------------------------------------------------------------------------- against the recordings
TRACES = sorted((ROOT / "docs/atlas/traces").glob("*.json"))


def series(sig, cycles):
    v = sig["v"]
    out, k = [], 0
    for c in range(cycles):
        while k + 1 < len(v) and v[k + 1][0] <= c:
            k += 1
        out.append(v[k][1])
    return out


@pytest.mark.parametrize("path", TRACES, ids=lambda p: p.stem)
def test_recorded_sweeps_follow_the_state_machine(path):
    t = json.loads(path.read_text())
    s = t.get("signals", {})
    if "eval_busy" not in s or "idx" not in s:
        pytest.skip("trace does not record the sequencer")
    n = t["cycles"]
    eb, ix = series(s["eval_busy"], n), series(s["idx"], n)
    c = 0
    sweeps = 0
    while c < n:
        if eb[c] == "1" and (c == 0 or eb[c - 1] == "0"):
            run = []
            while c < n and eb[c] == "1":
                run.append(int(ix[c])); c += 1
            if c < n:                                   # a sweep the recording saw end
                sweeps += 1
                assert len(run) == 2 * F["neng"]
                assert run == [e for e in range(F["neng"]) for _ in (0, 1)]
        else:
            c += 1
    assert sweeps >= 0


def test_at_least_one_recording_contains_a_whole_sweep():
    n = 0
    for p in TRACES:
        t = json.loads(p.read_text())
        s = t.get("signals", {})
        if "eval_busy" in s:
            n += sum(1 for a, b in zip(s["eval_busy"]["v"], s["eval_busy"]["v"][1:]) if a[1] == "1" and b[1] == "0")
    assert n >= 1


# ------------------------------------------------------------------------------------------------------ gates
CELLS = {c["id"]: c for c in G["cells"]}
INS = {b["id"]: b for b in G["inputs"]}


def test_five_registers_found_as_flops():
    bits = [r["bit"] for r in G["regs"]]
    assert bits == ["eval_busy", "idx[0]", "idx[1]", "idx[2]", "phase"]
    for r in G["regs"]:
        assert C[r["cell"]]["ff"] and CELLS[r["inst"]]["reg"] == r["bit"]


def test_every_edge_connects_known_ends():
    for src, dst, pin in G["edges"]:
        assert src in CELLS or src in INS, src
        assert dst in CELLS, dst
        assert pin in C[CELLS[dst]["cell"]]["pins"], (dst, pin)


def test_every_gate_input_is_driven_once():
    seen = {}
    for src, dst, pin in G["edges"]:
        assert (dst, pin) not in seen, (dst, pin)
        seen[(dst, pin)] = src
    for c in G["cells"]:
        want = [p for p in inputs_of(c["cell"]) if p not in ("CLK", "RESET_B", "SET_B")]
        for p in want:
            assert (c["id"], p) in seen, (c["id"], p)


def test_no_combinational_loops():
    succ = {}
    for src, dst, _ in G["edges"]:
        if src in CELLS and not CELLS[src]["ff"]:
            succ.setdefault(src, []).append(dst)
    state = {}

    def dfs(n):
        state[n] = 1
        for m in succ.get(n, []):
            if m in CELLS and CELLS[m]["ff"]:
                continue
            assert state.get(m) != 1, "loop through " + m
            if m not in state:
                dfs(m)
        state[n] = 2
    for n in list(succ):
        if n not in state:
            dfs(n)


def test_levels_decrease_toward_the_flops():
    for src, dst, _ in G["edges"]:
        if src in CELLS and not CELLS[src]["ff"] and not CELLS[dst]["ff"]:
            assert CELLS[src]["level"] > CELLS[dst]["level"]


def test_every_cell_type_has_liberty_functions():
    for t in {c["cell"] for c in G["cells"]}:
        assert t in C
        if not C[t]["ff"]:
            for o in outputs_of(t):
                parse(C[t]["func"][o])


def evaluate(state, bounds):
    """The next state the netlist computes: every gate from its Liberty function, the flops' D pins sampled."""
    val = {}
    regs = {r["inst"]: r["bit"] for r in G["regs"]}
    cur = {"eval_busy": state["eval_busy"], "phase": state["phase"],
           "idx[0]": state["idx"] & 1, "idx[1]": state["idx"] >> 1 & 1, "idx[2]": state["idx"] >> 2 & 1}
    for inst, bit in regs.items():
        val[inst] = cur[bit]
    for b in G["inputs"]:
        val[b["id"]] = bounds[b["id"]]
    drv = {(dst, pin): src for src, dst, pin in G["edges"]}
    fun = {}

    def get(n):
        if n in val:
            return val[n]
        c = CELLS[n]
        f = fun.setdefault(c["cell"], parse(C[c["cell"]]["func"][outputs_of(c["cell"])[0]]))
        args = {p: get(drv[(n, p)]) for p in inputs_of(c["cell"]) if (n, p) in drv}
        val[n] = f(args)
        return val[n]
    nxt = {regs[r["inst"]] if False else r["bit"]: get(drv[(r["inst"], "D")]) for r in G["regs"]}
    return nxt["eval_busy"], nxt["idx[0]"] | nxt["idx[1]"] << 1 | nxt["idx[2]"] << 2, nxt["phase"]


@pytest.mark.parametrize("sid", [s["id"] for s in F["states"] if s["eval_busy"]])
def test_gates_compute_the_state_machine_for_busy_states(sid):
    s = ST[sid]
    want = ST[OUT[(sid, 0)]]
    rng = random.Random(sid)
    for _ in range(64):
        bounds = {b["id"]: rng.randint(0, 1) for b in G["inputs"]}
        assert evaluate(s, bounds) == (want["eval_busy"], want["idx"], want["phase"]), sid


def test_gates_hold_idle_while_no_descriptor():
    fv = [b["id"] for b in G["inputs"] if b["net"].endswith("f_valid")]
    assert fv, "f_valid is a boundary input of the sequencer's logic"
    rng = random.Random(1)
    for _ in range(128):
        bounds = {b["id"]: rng.randint(0, 1) for b in G["inputs"]}
        for k in fv:
            bounds[k] = 0
        assert evaluate(ST[F["reset"]], bounds) == (0, 0, 0)


# ------------------------------------------------------------------------------------------------ transistors
def switch_eval(cell, args):
    """Static CMOS as switches: an n device conducts when its gate is 1, a p device when 0; nets settle to the
    rail they connect to. Iterates until no net changes, so multi-stage cells (an AND is a NAND and an inverter)
    settle too."""
    fets = C[cell]["fets"]
    v = {"VPWR": 1, "VGND": 0, "VPB": 1, "VNB": 0}
    v.update(args)
    for _ in range(12):
        parent = {}

        def find(a):
            parent.setdefault(a, a)
            while parent[a] != a:
                parent[a] = parent[parent[a]]; a = parent[a]
            return a
        for f in fets:
            g = v.get(f["g"])
            if g is None:
                continue
            if (f["type"] == "n" and g == 1) or (f["type"] == "p" and g == 0):
                parent[find(f["d"])] = find(f["s"])
        comp = {}
        for n in {x for f in fets for x in (f["d"], f["s"])} | {"VPWR", "VGND"}:
            comp.setdefault(find(n), set()).add(n)
        changed = False
        for members in comp.values():
            hi, lo = "VPWR" in members, "VGND" in members
            assert not (hi and lo), f"{cell}: rails shorted for {args}"
            if hi or lo:
                for m in members:
                    if m not in ("VPWR", "VGND") and v.get(m) != (1 if hi else 0):
                        v[m] = 1 if hi else 0; changed = True
        if not changed:
            break
    return v


COMB = sorted(t for t in C if not C[t]["ff"])


@pytest.mark.parametrize("cell", COMB)
def test_transistors_compute_the_liberty_function(cell):
    ins = inputs_of(cell)
    for out in outputs_of(cell):
        f = parse(C[cell]["func"][out])
        for bits in itertools.product((0, 1), repeat=len(ins)):
            args = dict(zip(ins, bits))
            assert switch_eval(cell, args).get(out) == f(args), (cell, out, args)


@pytest.mark.parametrize("cell", sorted(C))
def test_static_cmos_has_matched_networks(cell):
    fets = C[cell]["fets"]
    assert fets
    assert sum(f["type"] == "p" for f in fets) == sum(f["type"] == "n" for f in fets)


@pytest.mark.parametrize("cell", sorted(C))
def test_device_sizes_are_physical(cell):
    for f in C[cell]["fets"]:
        assert 0.15 <= f["l"] <= 1.0 and 0.3 <= f["w"] <= 5.0, f
        assert ("pfet" in f["model"]) == (f["type"] == "p")


@pytest.mark.parametrize("cell", sorted(C))
def test_devices_connect_to_ports_or_internal_nets(cell):
    ports = set(C[cell]["ports"])
    for f in C[cell]["fets"]:
        for n in (f["d"], f["g"], f["s"]):
            assert n in ports or n.startswith("a_") or n.startswith("net") or re.match(r"^[a-z_0-9#]+$", n), n
        assert f["b"] in ("VPB", "VNB")
        assert (f["b"] == "VPB") == (f["type"] == "p")


@pytest.mark.parametrize("cell", sorted(C))
def test_every_input_pin_drives_a_gate(cell):
    gates = {f["g"] for f in C[cell]["fets"]}
    for p in inputs_of(cell):
        assert p in gates, (cell, p)


# ------------------------------------------------------------------------------------------------- layout
def overlap(a, b):
    return a[1] < b[3] and b[1] < a[3] and a[2] < b[4] and b[2] < a[4]


@pytest.mark.parametrize("cell", sorted(C))
def test_layout_has_the_device_layers(cell):
    layers = {r[0] for r in C[cell]["layout"]}
    assert {"diff", "poly", "licon", "li1"} <= layers, layers


@pytest.mark.parametrize("cell", sorted(C))
def test_poly_crosses_diffusion(cell):
    lay = C[cell]["layout"]
    diff = [r for r in lay if r[0] == "diff"]
    poly = [r for r in lay if r[0] == "poly"]
    assert any(overlap(p, d) for p in poly for d in diff)


@pytest.mark.parametrize("cell", sorted(C))
def test_layout_rectangles_are_well_formed(cell):
    for r in C[cell]["layout"]:
        assert r[1] < r[3] and r[2] < r[4], r


# --------------------------------------------------------------------------------------------------- links
def test_rtl_block_is_the_committed_source():
    lines = (ROOT / L["rtl"]["file"]).read_text().splitlines()
    first = L["rtl"]["first"]
    assert lines[first - 1:first - 1 + len(L["rtl"]["lines"])] == L["rtl"]["lines"]


def test_registers_named_in_the_rtl_block():
    text = "\n".join(L["rtl"]["lines"])
    for r in F["regs"]:
        assert re.search(rf"\b{r}\b", text), r


def test_every_gate_cell_type_has_transistors_and_layout():
    for c in G["cells"]:
        t = C[c["cell"]]
        assert t["fets"] and t["layout"]


def test_sources_recorded_with_hashes():
    for k in ("rtl", "pkg", "netlist", "liberty", "spice", "gds"):
        s = L["sources"][k]
        assert s["file"] and re.match(r"^[0-9a-f]{16}$", s["sha256"])


def test_rtl_hash_matches_file():
    import hashlib
    p = ROOT / L["sources"]["rtl"]["file"]
    assert hashlib.sha256(p.read_bytes()).hexdigest()[:16] == L["sources"]["rtl"]["sha256"]


def test_gates_start_a_sweep_when_a_descriptor_waits_and_stage_a_is_free():
    """IDLE, f_valid=1, c_valid=0: the RTL starts whatever c_ready is; so must the gates, whatever else is at the edge."""
    fv = [b["id"] for b in G["inputs"] if b["net"].endswith("f_valid")]
    cv = [b["id"] for b in G["inputs"] if b["net"].endswith("u_mom.c_valid")]
    assert fv and cv
    rng = random.Random(2)
    for _ in range(128):
        bounds = {b["id"]: rng.randint(0, 1) for b in G["inputs"]}
        for k in fv:
            bounds[k] = 1
        for k in cv:
            bounds[k] = 0
        assert evaluate(ST[F["reset"]], bounds) == (1, 0, 0)


def test_gate_names_match_their_cell_types():
    for c in G["cells"]:
        assert c["cell"] == "sky130_fd_sc_hd__" + c["short"]
    for r in G["regs"]:
        assert CELLS[r["inst"]]["cell"] == r["cell"]


@pytest.mark.parametrize("cell", sorted(C))
def test_each_gate_net_drives_as_many_p_as_n_devices(cell):
    """In static CMOS every signal that drives a gate drives one P and one N device per finger."""
    from collections import Counter
    p = Counter(f["g"] for f in C[cell]["fets"] if f["type"] == "p")
    n = Counter(f["g"] for f in C[cell]["fets"] if f["type"] == "n")
    assert p == n, (cell, p, n)


def channels(lay):
    """Poly over diffusion, merged where touching: each is one transistor's channel (written here, not imported)."""
    diff = [r for r in lay if r[0] == "diff"]
    poly = [r for r in lay if r[0] == "poly"]
    found = []
    for p in poly:
        for d in diff:
            a = (max(p[1], d[1]), max(p[2], d[2]), min(p[3], d[3]), min(p[4], d[4]))
            if a[0] < a[2] and a[1] < a[3]:
                found.append(a)
    groups = []
    for a in sorted(set(found)):
        for g in groups:
            if any(a[0] <= m[2] and m[0] <= a[2] and a[1] <= m[3] and m[1] <= a[3] for m in g):
                g.append(a); break
        else:
            groups.append([a])
    return [(min(r[0] for r in g), min(r[1] for r in g), max(r[2] for r in g), max(r[3] for r in g)) for g in groups]


@pytest.mark.parametrize("cell", sorted(C))
def test_layout_has_one_channel_per_spice_transistor(cell):
    assert len(channels(C[cell]["layout"])) == len(C[cell]["fets"])


@pytest.mark.parametrize("cell", sorted(C))
def test_layout_channels_have_the_spice_widths_and_lengths(cell):
    ch = channels(C[cell]["layout"])
    drawn = sorted((round(min(c[2] - c[0], c[3] - c[1]), 2), round(max(c[2] - c[0], c[3] - c[1]), 2)) for c in ch)
    spice = sorted((round(min(f["l"], f["w"]), 2), round(max(f["l"], f["w"]), 2)) for f in C[cell]["fets"])
    assert drawn == spice, (cell, drawn, spice)


@pytest.mark.parametrize("cell", sorted(C))
def test_pmos_channels_sit_in_the_nwell(cell):
    lay = C[cell]["layout"]
    nw = [r for r in lay if r[0] == "nwell"]
    ch = channels(lay)
    inside = sum(1 for c in ch if any(n[1] <= c[0] and c[2] <= n[3] and n[2] <= c[1] and c[3] <= n[4] for n in nw))
    assert inside == sum(f["type"] == "p" for f in C[cell]["fets"])



# ------------------------------------------------------------------------------------- lens and die agree
def die_nets():
    d = json.loads((ROOT / "docs/atlas/die.json").read_text())
    toc = d["bin"]["toc"]["net_names"]
    import gzip
    raw = gzip.decompress((ROOT / "docs/atlas/die.bin").read_bytes())[toc["offset"]:toc["offset"] + toc["count"]]   # stored gzipped
    return d, raw.decode().split(chr(10))


def test_lens_and_die_are_the_same_hardened_run():
    d, _ = die_nets()
    assert d["run"]["netlist_sha256"][:16] == L["sources"]["netlist"]["sha256"]


def test_every_gate_output_is_a_wire_on_the_die():
    """The Lens links each gate to its output wire in the layout explorer; every one must exist there."""
    _, names = die_nets()
    have = set(names)
    for c in G["cells"]:
        net = next(iter(c["out"].values())).lstrip("\\").strip()
        assert net in have, (c["id"], net)
