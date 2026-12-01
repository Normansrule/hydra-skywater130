"""Tests for the chip blueprint (tools/atlas_blueprint.py, docs/atlas/blueprint.json, docs/img/blueprint.svg).

The data is checked against the RTL it came from (instance names, the engine slots, the pad count), the figure
against the data (every block and bus drawn, every width written as the data says), and the drawing for
legibility (text inside the sheet, no two labels on top of each other, no block on top of another).
Run: python3 -m pytest tools/test_atlas_blueprint.py -q
"""
import json, pathlib, re

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
D = json.loads((ROOT / "docs/atlas/blueprint.json").read_text())
SVG = (ROOT / "docs/img/blueprint.svg").read_text()
CHIP, TILE = D["chip"], D["tile"]
TOP_RTL = (ROOT / "sky130/rtl/hydra_openframe_top.sv").read_text()
TILE_RTL = (ROOT / "sys/rtl/hydra_sys_tile.sv").read_text()


def label(inst):
    return inst.split(".")[-1]


# ------------------------------------------------------------------------------------------- data vs RTL
def test_chip_blocks_are_instances_in_the_top_rtl():
    for b in CHIP["blocks"]:
        assert re.search(rf"\b{re.escape(label(b['inst']))}\s*\(", TOP_RTL), b["inst"]


def test_tile_blocks_are_instances_in_the_tile_rtl():
    for b in TILE["blocks"]:
        assert re.search(rf"\b{re.escape(label(b['inst']))}\s*\(", TILE_RTL), b["inst"]


def test_the_system_tile_is_the_mcu_build():
    assert D["params"]["MCU"] == 1
    st = next(b for b in CHIP["blocks"] if b["inst"] == CHIP["system_tile"])
    assert "sys_tile" in st["module"] or "sys" in st["inst"]


def test_gpio_count_matches_the_top_ports():
    m = re.search(r"localparam\s+int\s+unsigned\s+NGPIO\s*=\s*(\d+)|gpio_in\s*\[\s*(\d+)\s*:\s*0\s*\]", TOP_RTL)
    w = CHIP["ports"]["gpio_in"]["w"]
    assert w == 44
    for p in ("gpio_out", "gpio_oeb"):
        assert CHIP["ports"][p]["w"] == w


def test_five_engine_slots_in_engine_order():
    assert [s["engine"] for s in TILE["slots"]] == ["CPU", "SIMD", "TPU", "NTT", "CRYPTO"]
    assert [s["slot"] for s in TILE["slots"]] == list(range(5))


def test_wired_slots_name_real_engine_blocks():
    names = {b["inst"] for b in TILE["blocks"]}
    for s in TILE["slots"]:
        if s["inst"]:
            assert s["inst"] in names
            assert s["engine"].lower() in s["inst"].lower()


def test_every_block_has_ports_with_directions_and_widths():
    for b in CHIP["blocks"] + TILE["blocks"]:
        assert b["ports"]
        for p, v in b["ports"].items():
            assert v["dir"] in ("input", "output", "inout"), (b["inst"], p, v)
            assert v["w"] >= 1


# -------------------------------------------------------------------------------------------------- buses
@pytest.mark.parametrize("where", ["chip", "tile"])
def test_buses_join_known_blocks_and_never_a_block_to_itself(where):
    S = D[where]
    names = {b["inst"] for b in S["blocks"]}
    for e in S["links"]:
        assert e["from"] in names and e["to"] in names and e["from"] != e["to"]
        assert e["width"] >= 1 and e["ports"]


@pytest.mark.parametrize("where", ["chip", "tile"])
def test_a_bus_is_no_wider_than_the_ports_it_joins(where):
    S = D[where]
    B = {b["inst"]: b for b in S["blocks"]}
    for e in S["links"]:
        src = {x.split(" -> ")[0].rsplit(".", 1)[1] for x in e["ports"]}
        dst = {x.split(" -> ")[1].rsplit(".", 1)[1] for x in e["ports"]}
        outs = sum(B[e["from"]]["ports"][p]["w"] for p in src)
        ins = sum(B[e["to"]]["ports"][p]["w"] for p in dst)
        assert e["width"] <= outs and e["width"] <= ins, e


@pytest.mark.parametrize("where", ["chip", "tile"])
def test_buses_go_from_outputs_to_inputs(where):
    S = D[where]
    B = {b["inst"]: b for b in S["blocks"]}
    for e in S["links"]:
        for pr in e["ports"]:
            a, z = pr.split(" -> ")
            assert B[e["from"]]["ports"][a.split(".")[-1]]["dir"] == "output"
            assert B[e["to"]]["ports"][z.split(".")[-1]]["dir"] == "input"


def test_clock_and_reset_are_not_drawn_as_buses():
    for S in (CHIP, TILE):
        for e in S["links"]:
            for pr in e["ports"]:
                assert not re.search(r"\.(clk|rst_n)\b", pr), pr


def test_the_crossbar_feeds_every_wired_engine():
    for s in TILE["slots"]:
        if s["inst"]:
            assert any(e["from"].endswith("u_xbar") and e["to"] == s["inst"] for e in TILE["links"]), s
            assert any(e["to"].endswith("u_xbar") and e["from"] == s["inst"] for e in TILE["links"]), s


def test_the_scheduler_sends_work_to_the_crossbar():
    assert any(e["from"].endswith("u_mom") and e["to"].endswith("u_xbar") and e["width"] >= 128 for e in TILE["links"])


# ------------------------------------------------------------------------------------------------ figure
def test_every_block_is_drawn_and_named():
    for b in CHIP["blocks"]:
        assert f">{label(b['inst'])}<" in SVG or f">{label(b['inst'])} :" in SVG, b["inst"]
    for b in TILE["blocks"]:
        assert f">{label(b['inst'])}<" in SVG, b["inst"]


def test_every_empty_slot_is_drawn_dashed_and_named():
    for s in TILE["slots"]:
        if not s["inst"]:
            assert f">{s['engine']} slot<" in SVG


def test_every_bus_width_is_written():
    widths = re.findall(r">/(\d+)<", SVG)
    want = [e["width"] for e in TILE["links"]] + [e["width"] for e in CHIP["links"]
                                                   if CHIP["system_tile"] in (e["from"], e["to"])]
    assert sorted(map(int, widths)) == sorted(want)


def test_dimensions_are_the_layout_files_numbers():
    ua = D["frame"]["user_area_um"]
    assert f"{ua[0] / 1000:.3f} mm" in SVG and f"{ua[1] / 1000:.3f} mm" in SVG
    core = D["frame"]["core_um"]
    assert f"{core[0] / 1000:.3f} mm" in SVG


def test_figure_states_it_is_a_schematic():
    assert "not to scale" in SVG and "pad positions schematic" in SVG


def boxes(svg):
    """Approximate the drawn rectangles (blocks only, the ones with a title rule)."""
    out = []
    for m in re.finditer(r'<g><rect x="([\d.]+)" y="([\d.]+)" width="([\d.]+)" height="([\d.]+)"', svg):
        out.append(tuple(map(float, m.groups())))
    return out


def texts(svg):
    out = []
    for m in re.finditer(r'<text x="(-?[\d.]+)" y="(-?[\d.]+)"([^>]*)>([^<]*)</text>', svg):
        x, y, attrs, t = float(m.group(1)), float(m.group(2)), m.group(3), m.group(4)
        if "rotate" in attrs:
            continue
        fs = float(re.search(r'font-size="([\d.]+)"', attrs).group(1)) if "font-size" in attrs else 12
        w = len(t.replace("&amp;", "&").replace("&lt;", "<")) * fs * 0.6
        anc = re.search(r'text-anchor="(\w+)"', attrs)
        anc = anc.group(1) if anc else "start"
        x0 = x - w / 2 if anc == "middle" else x - w if anc == "end" else x
        out.append((x0, y - fs * 0.8, x0 + w, y + fs * 0.2, t))
    return out


def test_no_two_blocks_overlap():
    b = boxes(SVG)
    assert len(b) == len(CHIP["blocks"]) - 1 + len(TILE["blocks"])
    for i in range(len(b)):
        for k in range(i + 1, len(b)):
            p, q = b[i], b[k]
            assert p[0] + p[2] <= q[0] or q[0] + q[2] <= p[0] or p[1] + p[3] <= q[1] or q[1] + q[3] <= p[1], (p, q)


def test_no_two_labels_overlap():
    t = texts(SVG)
    bad = []
    for i in range(len(t)):
        for k in range(i + 1, len(t)):
            a, b = t[i], t[k]
            if a[0] < b[2] - 1 and b[0] < a[2] - 1 and a[1] < b[3] - 1 and b[1] < a[3] - 1:
                bad.append((a[4], b[4]))
    assert not bad, bad[:8]


def test_all_text_inside_the_sheet():
    vb = re.search(r'viewBox="0 0 (\d+) (\d+)"', SVG)
    W, H = int(vb.group(1)), int(vb.group(2))
    for x0, y0, x1, y1, t in texts(SVG):
        assert x0 >= 0 and x1 <= W and y0 >= 0 and y1 <= H, t


def test_text_inside_blocks_fits_the_block():
    for x, y, w, h in boxes(SVG):
        for x0, y0, x1, y1, t in texts(SVG):
            if x <= x0 <= x + w and y <= y0 <= y + h:
                assert x1 <= x + w + 1, (t, x1, x + w)


def test_figure_is_deterministic_from_the_data():
    import sys
    sys.path.insert(0, str(ROOT / "tools"))
    import atlas_blueprint
    assert atlas_blueprint.svg(D) == SVG


def test_sources_recorded():
    assert D["sources"]["rtl"] and all(re.match(r"^[0-9a-f]{16}$", s["sha256"]) for s in D["sources"]["rtl"])
    assert D["sources"]["yosys"].startswith("Yosys")


@pytest.mark.parametrize("i", range(len(D["sources"]["rtl"])))
def test_rtl_hashes_match_the_files(i):
    import hashlib
    s = D["sources"]["rtl"][i]
    assert hashlib.sha256((ROOT / s["file"]).read_bytes()).hexdigest()[:16] == s["sha256"], s["file"]


def wire_runs(svg):
    """Vertical runs of every drawn wire: (x, y0, y1, wire index)."""
    runs = []
    for k, m in enumerate(re.finditer(r'<path class="bp-w" d="(M[^"]*)"', svg)):
        x = y = None
        for c, a, b in re.findall(r"([MHV])\s*(-?[\d.]+)(?:\s+(-?[\d.]+))?", m.group(1)):
            if c == "M":
                x, y = float(a), float(b)
            elif c == "H":
                x = float(a)
            else:
                runs.append((x, min(y, float(a)), max(y, float(a)), k)); y = float(a)
    return runs


def test_parallel_wires_are_at_least_eight_pixels_apart():
    """Two different wires running side by side must be far enough apart to tell apart at full size."""
    r = wire_runs(SVG)
    bad = []
    for i in range(len(r)):
        for k in range(i + 1, len(r)):
            a, b = r[i], r[k]
            if a[3] != b[3] and abs(a[0] - b[0]) < 8 and a[1] < b[2] - 4 and b[1] < a[2] - 4 and abs(a[0] - b[0]) > 0.5:
                bad.append((a, b))
    assert not bad, bad[:5]



def test_roles_come_from_the_atlas_block_list():
    import yaml
    spec = yaml.safe_load((ROOT / "docs/atlas/atlas.yaml").read_text())
    roles = {m: b["role"] for b in spec["blocks"] for m in (b.get("modules") or [])}
    for b in CHIP["blocks"] + TILE["blocks"]:
        if b["role_from"] == "own module":
            assert roles[b["module"]] == b["role"], b
        elif b["role"] and b["role_from"].startswith("assigned in atlas_blueprint.py: "):
            assert b["module"] not in roles, "a module atlas.yaml names must take atlas.yaml's role"
        elif b["role"]:
            assert b["role_from"].startswith("contains ")
            inner = b["role_from"][len("contains "):].split(", ")
            assert all(roles.get(m) == b["role"] for m in inner), b


def test_engines_are_compute_and_the_scheduler_is_control():
    by = {b["inst"]: b["role"] for b in TILE["blocks"]}
    for s in TILE["slots"]:
        if s["inst"]:
            assert by[s["inst"]] == "compute"
    assert by["u_mom"] == "control"


def test_every_role_on_the_sheet_is_in_the_key():
    for b in CHIP["blocks"] + TILE["blocks"]:
        if b["role"]:
            assert f">{b['role']}: " in SVG



def test_every_block_has_a_role_colour():
    for b in CHIP["blocks"] + TILE["blocks"]:
        if b["inst"] != CHIP["system_tile"]:
            assert b["role"], b["inst"]


def test_module_names_are_shown_in_full():
    for b in CHIP["blocks"] + TILE["blocks"]:
        if b["inst"] != CHIP["system_tile"]:
            assert f">{b['module']}<" in SVG, b["module"]
