#!/usr/bin/env python3
"""
atlas_blueprint.py -- the whole chip as a blueprint, drawn from the elaborated design.

Yosys elaborates the OpenFrame chip top (sky130/rtl/hydra_openframe_top.sv, the MCU build: MCU=1) from the same
source list `make sky130-mcu` simulates. From that elaboration this reads, and nothing else:
  - every block instance at chip level and inside the system tile, with each port's direction and width;
  - every connection between two blocks: the wires two ports share, counted bit by bit;
  - which of the cross-bar's five engine slots have an engine wired to them in this build;
  - the chip's own ports (the OpenFrame pad signals and their widths).
Lengths on the sheet come from files too: the OpenFrame user area from Caravel's openframe_project_wrapper.def,
the hardened core block from docs/tapeout/facts.json. Block boxes are a schematic, not to scale, and say so.

Written to docs/atlas/blueprint.json (with the sources' sha256) and drawn as docs/img/blueprint.svg.

  python3 tools/atlas_blueprint.py            elaborate (needs sv2v, yosys and the submodules) and draw
  python3 tools/atlas_blueprint.py --check    blueprint.json is current with the sources (when they are present)
                                              and the figure matches blueprint.json
"""
import hashlib, html as H, json, os, pathlib, re, shutil, subprocess, sys, tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
HOME = pathlib.Path.home()
OUT = ROOT / "docs/atlas/blueprint.json"
SVG = ROOT / "docs/img/blueprint.svg"
TOP = "openframe_project_wrapper"
WRAPPER_DEF = ROOT / "build/ext/caravel/def/openframe_project_wrapper.def"
FACTS = ROOT / "docs/tapeout/facts.json"
esc = lambda s: H.escape(str(s), quote=True)
ENGINES = ["CPU", "SIMD", "TPU", "NTT", "CRYPTO"]          # the cross-bar's slots, in engine_e order (mom_pkg.sv)

HYDRA = ("mom/rtl/*.sv mom/hydra_mom_pins.sv common/rtl/hydra_rst_sync.sv common/rtl/hydra_padmux.sv "
         "common/rtl/hydra_i2c_gpio.sv common/rtl/mom_xbar.sv engines/tpu/rtl/*.sv engines/simd/rtl/*.sv mem/rtl/*.sv "
         "sec/rtl/hydra_sha256.sv sec/rtl/hydra_sha256_stream.sv sec/rtl/hydra_measure.sv sec/rtl/hydra_secure_boot.sv "
         "sys/rtl/hydra_engine_tpu.sv sys/rtl/hydra_engine_simd.sv sys/rtl/hydra_engine_tpu_dma.sv sys/rtl/hydra_engine_gpu.sv "
         "sys/rtl/hydra_cpu_sram.sv sys/rtl/hydra_engine_cpu.sv sys/rtl/hydra_abi_v2.sv sys/rtl/hydra_sys_tile.sv "
         "sky130/rtl/hydra_openframe_top.sv")


def sha(p):
    return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()[:16]


def tool(name):
    for d in (os.environ.get("PATH", "").split(":") + [str(HOME / "oss-cad-suite/bin")]):
        p = pathlib.Path(d) / name
        if p.exists():
            return str(p)
    return None


def sources():
    import glob
    hydra = [f for pat in HYDRA.split() for f in sorted(glob.glob(str(ROOT / pat)))]
    mk = (ROOT / "Makefile").read_text()
    # the CPU's cached build, exactly as the Makefile lists it for sky130-mcu
    cpu = []
    r = subprocess.run(["make", "-s", "-n", "-C", str(ROOT), "sky130-mcu"], capture_output=True, text=True)
    m = re.search(r"(ext/sixfold-cpu/src/Opcode_pkg\.sv.*?ext/sixfold-cpu/fpga/rtl/Main_Memory\.sv)", r.stdout.replace("\\\n", " "), re.S)
    if m:
        cpu = [str(ROOT / f) for f in m.group(1).split()]
    gpu = sorted(glob.glob(str(ROOT / "ext/pixelstorm-gpu/rtl/ps_*.v")))
    sram = sorted(glob.glob(str(HOME / ".ciel/ciel/sky130/versions/*/sky130A/libs.ref/sky130_sram_macros/verilog/sky130_sram_2kbyte_1rw1r_32x512_8.v")))
    return hydra, cpu, gpu, sram[:1]


def elaborate():
    hydra, cpu, gpu, sram = sources()
    sv2v, yosys = tool("sv2v"), tool("yosys")
    if not (sv2v and yosys and cpu and gpu and sram):
        return None, "sv2v, yosys, the CPU and GPU submodules or the SRAM model not present"
    with tempfile.TemporaryDirectory() as d:
        a, b, j = f"{d}/hydra.v", f"{d}/cpu.v", f"{d}/design.json"
        subprocess.run([sv2v, "-DSYNTHESIS_OFF", *hydra], check=True, stdout=open(a, "w"), cwd=ROOT)
        subprocess.run([sv2v, *cpu], check=True, stdout=open(b, "w"), cwd=ROOT)
        script = (f"read_verilog -lib {sram[0]}; read_verilog {a} {b} {' '.join(gpu)}; "
                  f"hierarchy -top {TOP} -chparam MCU 1; proc; opt_clean; write_json {j}")
        subprocess.run([yosys, "-q", "-p", script], check=True, capture_output=True, text=True, cwd=ROOT)
        design = json.loads(pathlib.Path(j).read_text())
        ver = subprocess.run([yosys, "-V"], capture_output=True, text=True).stdout.strip()
    srcs = {"rtl": [{"file": str(pathlib.Path(f).relative_to(ROOT)), "sha256": sha(f)} for f in hydra],
            "cpu_files": len(cpu), "gpu_files": len(gpu), "yosys": ver,
            "sv2v": subprocess.run([sv2v, "--version"], capture_output=True, text=True).stdout.strip()}
    return (design, srcs), None


def short(t):
    return t.split("\\")[-1] if not t.startswith("$paramod") else re.sub(r"^\$paramod\$?[0-9a-f]*\\?", "", t).split("\\")[0]


def blocks_of(design, mod):
    """The submodule instances of one module: name, module, and each port's direction, width and bits."""
    M = design["modules"]
    out = []
    for name, c in sorted(M[mod]["cells"].items()):
        t = c["type"]
        if t.startswith("$") and not t.startswith("$paramod"):
            continue
        sub = M.get(t, {})
        ports = {}
        for p, bits in c["connections"].items():
            dirn = sub.get("ports", {}).get(p, {}).get("direction") or c.get("port_directions", {}).get(p, "?")
            ports[p] = {"dir": dirn, "w": len(bits), "bits": bits}
        mname = sub.get("attributes", {}).get("hdlname") or short(t)
        out.append({"inst": name, "module": mname.split(" ")[-1] if isinstance(mname, str) else short(t), "type": t,
                    "ports": ports})
    return out


GLOBAL = ("clk", "rst_n")                                 # reach every block; drawn once in the note, not as buses


def links(blocks):
    """Every bus between two blocks: the bits an output port of one drives into input ports of the other, counted
    bit by bit, with the ports on each side. Clock and reset reach every block and are left out."""
    drv, sinks = {}, {}
    for b in blocks:
        for p, v in b["ports"].items():
            if p in GLOBAL:
                continue
            for bit in v["bits"]:
                if not isinstance(bit, int):
                    continue
                if v["dir"] == "output":
                    drv[bit] = (b["inst"], p)
                elif v["dir"] == "input":
                    sinks.setdefault(bit, []).append((b["inst"], p))
    pairs = {}
    for bit, (src, sp) in drv.items():
        for dst, dp in sinks.get(bit, []):
            if dst == src:
                continue
            e = pairs.setdefault((src, dst), {"from": src, "to": dst, "bits": set(), "ports": set()})
            e["bits"].add(bit); e["ports"].add(f"{src}.{sp} -> {dst}.{dp}")
    return [{"from": e["from"], "to": e["to"], "width": len(e["bits"]), "ports": sorted(e["ports"])}
            for e in sorted(pairs.values(), key=lambda e: (e["from"], e["to"]))]


# Blocks on this sheet that the atlas's block list (atlas.yaml) does not name, with the reason for their role.
EXTRA_ROLES = {"hydra_i2c_gpio": ("signal", "I2C and GPIO", "an I2C target and GPIO port: it moves data between pads and the tile")}


def atlas_roles():
    """Module -> (role, label) from docs/atlas/atlas.yaml, the page's own block list."""
    import yaml
    spec = yaml.safe_load((ROOT / "docs/atlas/atlas.yaml").read_text())
    out = {}
    for blk in spec.get("blocks", []):
        for m in blk.get("modules", []) or []:
            out.setdefault(m, (blk.get("role"), blk.get("label")))
    return out


def descendants(M, t, seen=None):
    """Every module name instantiated under module type t, at any depth."""
    seen = set() if seen is None else seen
    for c in M.get(t, {}).get("cells", {}).values():
        ct = c["type"]
        if ct.startswith("$") and not ct.startswith("$paramod"):
            continue
        name = (M.get(ct, {}).get("attributes", {}).get("hdlname") or short(ct)).split(" ")[-1]
        if ct not in seen:
            seen.add(ct)
            yield name
            yield from descendants(M, ct, seen)


def extract(design, srcs):
    M = design["modules"]
    st = next(k for k in M if k.endswith("hydra_sys_tile") or re.search(r"\\hydra_sys_tile$", k))
    chip = blocks_of(design, TOP)
    tile = blocks_of(design, st)
    # top ports, the system tile's ports seen from the chip, and the cross-bar's slots
    top_ports = {p: {"dir": v["direction"], "w": len(v["bits"])} for p, v in M[TOP]["ports"].items()}
    xbar = next(b for b in tile if b["module"].endswith("mom_xbar") or b["inst"].endswith("u_xbar"))
    engines = [b for b in tile if b is not xbar and "eng_valid" in b["ports"]]
    slots = []
    for i, nm in enumerate(ENGINES):
        bit = xbar["ports"]["eng_valid"]["bits"][i]
        who = next((e["inst"] for e in engines if bit in e["ports"]["eng_valid"]["bits"]), None)
        slots.append({"slot": i, "engine": nm, "inst": who, "tied": bit if isinstance(bit, str) else None})
    roles = atlas_roles()

    def role_of(b):
        """The block's role on the atlas: its own module's, else the role most of the modules inside it have."""
        own = roles.get(b["module"])
        if own:
            return own[0], own[1], "own module"
        found = {}
        for m in descendants(M, b["type"]):
            if m in roles:
                found.setdefault(roles[m][0], []).append(m)
        if not found:
            extra = EXTRA_ROLES.get(b["module"])
            return (extra[0], extra[1], "assigned in atlas_blueprint.py: " + extra[2]) if extra else (None, None, None)
        r = max(sorted(found), key=lambda k: len(found[k]))
        return r, None, "contains " + ", ".join(sorted(set(found[r]))[:4])
    strip = lambda bl: [{"inst": b["inst"], "module": short(b["type"]) if b["type"].startswith("$paramod") and "\\" in b["type"] else b["module"],
                         "role": role_of(b)[0], "title": role_of(b)[1], "role_from": role_of(b)[2],
                         "ports": {p: {"dir": v["dir"], "w": v["w"]} for p, v in sorted(b["ports"].items())}} for b in bl]
    sys_inst = next(b["inst"] for b in chip if "hydra_sys_tile" in b["type"])
    data = {"_comment": "Generated by tools/atlas_blueprint.py from a Yosys elaboration; do not edit.",
            "top": TOP, "params": {"MCU": 1}, "sources": srcs,
            "chip": {"blocks": strip(chip), "links": links(chip), "ports": top_ports, "system_tile": sys_inst},
            "tile": {"blocks": strip(tile), "links": links(tile), "slots": slots},
            "frame": frame()}
    return data


def frame():
    out = {}
    if WRAPPER_DEF.exists():
        t = WRAPPER_DEF.read_text(errors="replace")
        dbu = int(re.search(r"UNITS DISTANCE MICRONS (\d+)", t).group(1))
        a = [int(v) / dbu for v in re.search(r"DIEAREA \( (\d+) (\d+) \) \( (\d+) (\d+) \)", t).groups()]
        out["user_area_um"] = [a[2] - a[0], a[3] - a[1]]
        out["user_area_src"] = {"file": str(WRAPPER_DEF.relative_to(ROOT)), "sha256": sha(WRAPPER_DEF)}
    if FACTS.exists():
        f = json.loads(FACTS.read_text())["targets"].get("openframe_core", {})
        die = next((x for x in f.get("facts", []) if x["name"] == "die width x height"), None)
        if die:
            out["core_um"] = [float(v) for v in die["value"].split(" x ")]
            out["core_src"] = {"file": die["source_file"], "run": f.get("run")}
    return out


# ------------------------------------------------------------------------------------------------- drawing
# the atlas's role colours (atlas_theme DARK), bright enough to read on blueprint paper
ROLE = {"signal": "#86a8ff", "control": "#ffc145", "compute": "#d197f2", "memory": "#67cf8b", "secure": "#ff8a8a"}
ROLE_WORD = {"signal": "data and requests", "control": "decisions, registers", "compute": "engines",
             "memory": "banks, streamers", "secure": "security IP"}
BP = {"paper": "#0e3a6e", "paper2": "#0b315e", "grid": "#2e5f97", "grid2": "#4a7fb8", "ink": "#e9f2ff",
      "ink2": "#a9c6ec", "accent": "#ffd27a", "cut": "#7fb2ea"}

# where each block sits on the sheet (a schematic placement, by role); anything not listed is placed in order
PLACE_CHIP = {"u_rst": (0, 0), "u_padmux": (0, 1), "u_i2c_gpio": (0, 2)}
PLACE_TILE = {"u_spi": (0, 0), "u_regs": (1, 0), "u_mom": (2, 0), "u_xbar": (3, 0),
              "g_abi_v2.u_abi": (2, 1), "g_sboot.u_sboot": (1, 1),
              "g_real_cpu.u_cpu": (4, 0), "g_real_simd.u_simd": (4, 1), "g_real_tpu.u_tpu": (4, 2)}


def label(inst):
    return inst.split(".")[-1]


def svg(data):
    W, Hh = 1900, 1040
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {Hh}" width="{W}" height="{Hh}" role="img" '
         f'aria-labelledby="bp-t bp-d" font-family="ui-monospace,Menlo,Consolas,monospace">',
         '<title id="bp-t">HYDRA-130 OpenFrame chip, MCU build: blueprint</title>']
    chip, tile = data["chip"], data["tile"]
    desc = (f"Schematic from a Yosys elaboration of {data['top']} with MCU=1: {len(chip['blocks'])} chip-level blocks, "
            f"{len(tile['blocks'])} in the system tile, {len(tile['links'])} block-to-block buses in the tile; engine slots "
            + ", ".join(f"{s['engine']} {'wired to ' + label(s['inst']) if s['inst'] else 'empty'}" for s in tile["slots"]) + ".")
    o.append(f'<desc id="bp-d">{esc(desc)}</desc>')
    o.append('<defs><pattern id="bp-g" width="20" height="20" patternUnits="userSpaceOnUse">'
             f'<path d="M20 0H0V20" fill="none" stroke="{BP["grid"]}" stroke-width=".5"/></pattern>'
             '<pattern id="bp-G" width="100" height="100" patternUnits="userSpaceOnUse">'
             f'<rect width="100" height="100" fill="url(#bp-g)"/><path d="M100 0H0V100" fill="none" stroke="{BP["grid2"]}" stroke-width=".8"/></pattern>'
             f'<marker id="bp-a" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="9" markerHeight="9" markerUnits="userSpaceOnUse" orient="auto-start-reverse">'
             f'<path d="M0 0L10 5L0 10z" fill="context-stroke"/></marker></defs>')
    o.append(f'<rect width="{W}" height="{Hh}" fill="{BP["paper"]}"/><rect width="{W}" height="{Hh}" fill="url(#bp-G)"/>')
    o.append(f'<rect x="16" y="16" width="{W - 32}" height="{Hh - 32}" fill="none" stroke="{BP["ink"]}" stroke-width="2"/>'
             f'<rect x="24" y="24" width="{W - 48}" height="{Hh - 48}" fill="none" stroke="{BP["ink"]}" stroke-width=".8"/>')
    # zone markers along the border, as on a drawing sheet
    for k in range(8):
        x = 24 + (W - 48) * (k + .5) / 8
        o.append(f'<text x="{x:.0f}" y="21" fill="{BP["ink2"]}" font-size="9" text-anchor="middle">{k + 1}</text>')
    for k in range(5):
        y = 24 + (Hh - 48) * (k + .5) / 5
        o.append(f'<text x="20" y="{y:.0f}" fill="{BP["ink2"]}" font-size="9" text-anchor="middle">{"ABCDE"[k]}</text>')
    # the chip frame: OpenFrame user area, with its real size
    fx, fy, fw, fh = 70, 70, 1400, 840
    ua = data["frame"].get("user_area_um")
    o.append(f'<rect x="{fx}" y="{fy}" width="{fw}" height="{fh}" fill="{BP["paper2"]}" fill-opacity=".55" stroke="{BP["ink"]}" stroke-width="1.6"/>')
    o.append(f'<text x="{fx + 10}" y="{fy + 20}" fill="{BP["ink"]}" font-size="14" font-weight="700">{esc(data["top"])}  (MCU=1)</text>')
    if ua:
        o.append(dim_h(fx, fx + fw, fy + fh + 26, f"{ua[0] / 1000:.3f} mm  OpenFrame user area (Caravel openframe_project_wrapper.def)"))
        o.append(dim_v(fx - 30, fy, fy + fh, f"{ua[1] / 1000:.3f} mm"))
    # pads: the chip's GPIO ports, one tick per bit, round the frame (positions schematic)
    n = chip["ports"].get("gpio_in", {}).get("w", 0)
    per = [n // 4 + (1 if i < n % 4 else 0) for i in range(4)]
    k = 0
    for side, cnt in enumerate(per):
        for i in range(cnt):
            t = (i + 1) / (cnt + 1)
            if side == 0:
                x, y, w_, h_ = fx + fw * t - 4, fy - 10, 8, 10
            elif side == 1:
                x, y, w_, h_ = fx + fw, fy + fh * t - 4, 10, 8
            elif side == 2:
                x, y, w_, h_ = fx + fw * (1 - t) - 4, fy + fh, 8, 10
            else:
                x, y, w_, h_ = fx - 10, fy + fh * (1 - t) - 4, 10, 8
            o.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w_}" height="{h_}" fill="none" stroke="{BP["ink2"]}" stroke-width="1"/>')
            k += 1
    o.append(f'<text x="{fx + fw - 10}" y="{fy - 16}" fill="{BP["ink2"]}" font-size="11" text-anchor="end">'
             f'{n} GPIO pads (gpio_in / gpio_out / gpio_oeb [{n - 1}:0]); pad positions schematic</text>')
    # chip-level blocks in a column on the left; the system tile fills the rest
    boxes = {}
    col_x, col_y = fx + 30, fy + 50
    for b in chip["blocks"]:
        if b["inst"] == chip["system_tile"]:
            continue
        r = PLACE_CHIP.get(b["inst"], (0, len(boxes)))
        boxes[b["inst"]] = (col_x, col_y + r[1] * 150, 190, 110)
    sx, sy, sw, sh = fx + 260, fy + 50, fw - 290, fh - 90
    boxes[chip["system_tile"]] = (sx, sy, sw, sh)
    o.append(f'<rect x="{sx}" y="{sy}" width="{sw}" height="{sh}" fill="none" stroke="{BP["ink"]}" stroke-width="1.4" stroke-dasharray="10 4 2 4"/>'
             f'<text x="{sx + 10}" y="{sy + 18}" fill="{BP["ink"]}" font-size="13" font-weight="700">{esc(label(chip["system_tile"]))} : hydra_sys_tile</text>'
             f'<text x="{sx + sw - 10}" y="{sy + 18}" fill="{BP["ink2"]}" font-size="10" text-anchor="end">clock and reset (u_rst) reach every block; not drawn. '
             f'Arrow: from the driving port. /n: bits.</text>')
    # tile blocks on a 5 x 3 grid inside the tile
    gx0, gy0, cw, rh, bw, bh = sx + 24, sy + 44, (sw - 48) / 5, (sh - 150) / 3, 160, 100
    tb = {}
    # the engines' column sits further right: the cross-bar fans out to every engine slot through that channel
    colx = lambda c: gx0 + c * cw + (cw - bw) / 2 + (44 if c == 4 else 0)
    used = set(PLACE_TILE.values())
    free = [(c, r) for r in range(3) for c in range(5) if (c, r) not in used]
    for b in tile["blocks"]:
        c, r = PLACE_TILE.get(b["inst"]) or free.pop(0)
        tb[b["inst"]] = (colx(c), gy0 + r * rh + (rh - bh) / 2, bw, bh)
    # empty engine slots, after the real engines, dashed
    empty = [s for s in tile["slots"] if not s["inst"]]
    for k, s in enumerate(empty):
        tb[f"slot:{s['engine']}"] = (colx(4), gy0 + 3 * rh + 4 + k * 52, bw, 44)
    # buses inside the tile: orthogonal, through the channels between columns and the gaps between rows,
    # each on its own lane so no two run on top of each other
    col = lambda inst: PLACE_TILE.get(inst, (None,))[0]
    cxs = {c: colx(c) for c in range(5)}
    row_bottom = lambda r: gy0 + r * rh + (rh - bh) / 2 + bh
    lane_ch, lane_gap, slot = {}, {}, {}
    cands, wires = [], []

    def side_y(inst, side):
        """The next free point on one side of a box, so wires entering or leaving it do not share a spot."""
        x, y, w, h = tb[inst]
        k = slot.get((inst, side), 0)
        slot[(inst, side)] = k + 1
        return y + 30 + (k % 5) * 14

    def chan_x(c):                       # the channel to the right of column c
        k = lane_ch.get(c, 0); lane_ch[c] = k + 1
        return cxs[c] + bw + 8 + (k % 9) * 9

    def gap_y(r):                        # the gap under row r
        k = lane_gap.get(r, 0); lane_gap[r] = k + 1
        return row_bottom(r) + 10 + (k % 8) * 6
    for e in sorted(tile["links"], key=lambda e: -e["width"]):
        if e["from"] not in tb or e["to"] not in tb:
            continue
        a, z = tb[e["from"]], tb[e["to"]]
        ca, cz = round((a[0] - gx0) / cw), round((z[0] - gx0) / cw)
        ra, rz = round((a[1] - gy0) / rh), round((z[1] - gy0) / rh)
        w_ = 1 + min(3, e["width"] / 64)
        if cz > ca:                                              # rightward
            y0, y1 = side_y(e["from"], "R"), side_y(e["to"], "L")
            x0, x1 = a[0] + a[2], z[0]
            if cz == ca + 1:
                mx = chan_x(ca)
                path = f"M{x0:.1f} {y0:.1f}H{mx:.1f}V{y1:.1f}H{x1:.1f}"
                lx, ly = (x0 + mx) / 2 + 2, y0 - 3
            else:
                m1, gy, m2 = chan_x(ca), gap_y(max(ra, rz) if ra == rz else min(ra, rz)), chan_x(cz - 1)
                path = f"M{x0:.1f} {y0:.1f}H{m1:.1f}V{gy:.1f}H{m2:.1f}V{y1:.1f}H{x1:.1f}"
                lx, ly = (m1 + m2) / 2, gy - 3
        elif cz < ca:                                            # leftward: leave on the left, enter on the right
            y0, y1 = side_y(e["from"], "L"), side_y(e["to"], "R")
            x0, x1 = a[0], z[0] + z[2]
            m1, gy, m2 = chan_x(ca - 1) if ca - 1 >= 0 else a[0] - 12, gap_y(max(ra, rz)), chan_x(cz)
            if cz == ca - 1:
                path = f"M{x0:.1f} {y0:.1f}H{m2:.1f}V{y1:.1f}H{x1:.1f}"
                lx, ly = (x0 + m2) / 2, y0 - 3
            else:
                path = f"M{x0:.1f} {y0:.1f}H{m1:.1f}V{gy:.1f}H{m2:.1f}V{y1:.1f}H{x1:.1f}"
                lx, ly = (m1 + m2) / 2, gy - 3
        else:                                                    # same column: bottom to top (or top to bottom)
            k = slot.get((e["from"], "V"), 0); slot[(e["from"], "V")] = k + 1
            xx = a[0] + 20 + k * 14
            if rz > ra:
                path = f"M{xx:.1f} {a[1] + a[3]:.1f}V{z[1]:.1f}"
                lx, ly = xx + 18, (a[1] + a[3] + z[1]) / 2
            else:
                path = f"M{xx + 60:.1f} {a[1]:.1f}V{z[1] + z[3]:.1f}"
                lx, ly = xx + 78, (a[1] + z[1] + z[3]) / 2
        rc = ROLE.get(next((b.get("role") for b in tile["blocks"] if b["inst"] == e["from"]), None), BP["ink2"])
        o.append(f'<path class="bp-w" d="{path}" fill="none" stroke="{rc}" stroke-width="{w_:.2f}" marker-end="url(#bp-a)">'
                 f'<title>{esc(label(e["from"]))} to {esc(label(e["to"]))}: {e["width"]} bits ({esc("; ".join(e["ports"][:6]))}'
                 f'{"; ..." if len(e["ports"]) > 6 else ""})</title></path>'
                 )
        cands.append(end_label(path, e["width"]))
        wires.append(path)
    # the cross-bar's empty slots: its tied-off ports, dashed
    if "u_xbar" in tb:
        xb = tb["u_xbar"]
        for k_, s_ in enumerate(t for t in tile["slots"] if not t["inst"]):
            z = tb[f"slot:{s_['engine']}"]
            mx = chan_x(3)
            d = f"M{xb[0] + xb[2]:.1f} {xb[1] + xb[3] - 8 - 9 * k_:.1f}H{mx:.1f}V{z[1] + z[3] / 2:.1f}H{z[0]:.1f}"
            wires.append(d)
            o.append(f'<path class="bp-w" d="{d}" fill="none" stroke="{BP["cut"]}" stroke-width="1" stroke-dasharray="5 4"/>')
    o.extend(place_labels(cands, [(x, y, x + w, y + h) for x, y, w, h in tb.values()], segments(wires)))
    for inst, (x, y, w, h) in tb.items():
        if inst.startswith("slot:"):
            nm = inst[5:]
            o.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="none" stroke="{BP["cut"]}" stroke-width="1.2" stroke-dasharray="6 4"/>'
                     f'<text x="{x + w / 2}" y="{y + 18}" fill="{BP["ink2"]}" font-size="11" text-anchor="middle">{nm} slot</text>'
                     f'<text x="{x + w / 2}" y="{y + 33}" fill="{BP["ink2"]}" font-size="9.5" text-anchor="middle">no engine in this build</text>')
            continue
        b = next(b for b in tile["blocks"] if b["inst"] == inst)
        o.append(block(x, y, w, h, b))
    for inst, (x, y, w, h) in boxes.items():
        if inst == chip["system_tile"]:
            continue
        b = next(b for b in chip["blocks"] if b["inst"] == inst)
        o.append(block(x, y, w, h, b))
    # chip-level buses between the left-hand blocks and the system tile, each direction on its own line
    k = {}
    for e in chip["links"]:
        st = chip["system_tile"]
        if st not in (e["from"], e["to"]):
            continue
        other = e["to"] if e["from"] == st else e["from"]
        if other not in boxes:
            continue
        x, y, w, h = boxes[other]
        n_ = k.get(other, 0); k[other] = n_ + 1
        yy = y + 40 + n_ * 22
        into = e["to"] == st
        d = f"M{x + w} {yy}H{sx}" if into else f"M{sx} {yy}H{x + w}"
        src = next((b for b in chip["blocks"] + tile["blocks"] if b["inst"] == e["from"]), {})
        rc = ROLE.get(src.get("role"), BP["ink2"])
        o.append(f'<path class="bp-w" d="{d}" fill="none" stroke="{rc}" stroke-width="{1 + min(3, e["width"] / 64):.2f}" marker-end="url(#bp-a)">'
                 f'<title>{esc(label(e["from"]))} to {esc(label(e["to"]))}: {e["width"]} bits</title></path>'
                 f'<text x="{(x + w + sx) / 2}" y="{yy - 4}" fill="{BP["accent"]}" font-size="10" text-anchor="middle">/{e["width"]}</text>')
    # the key to the colours: the atlas's roles, for the roles on this sheet
    used = [r for r in ROLE if any(b.get("role") == r for b in chip["blocks"] + tile["blocks"])]
    lx, ly = fx + 30, fy + fh - 40 - 22 * len(used)
    o.append(f'<text x="{lx}" y="{ly - 10}" fill="{BP["ink"]}" font-size="11" font-weight="700">ROLE (atlas colours)</text>')
    for k_, r in enumerate(used):
        yy = ly + 22 * k_
        o.append(f'<rect x="{lx}" y="{yy}" width="26" height="12" fill="{ROLE[r]}"/>'
                 f'<text x="{lx + 34}" y="{yy + 10}" fill="{BP["ink2"]}" font-size="10">{r}: {ROLE_WORD[r]}</text>')
    o.append(f'<text x="{lx}" y="{ly + 22 * len(used) + 8}" fill="{BP["ink2"]}" font-size="9.5">wire colour: its driving block</text>')
    # the hardened core block, with its real size (a separate block today)
    core = data["frame"].get("core_um")
    if core:
        cx, cy, cs = 1530, 70, 150
        o.append(f'<rect x="{cx}" y="{cy + 20}" width="{cs}" height="{cs}" fill="none" stroke="{BP["ink"]}" stroke-width="1.2"/>'
                 f'<path d="M{cx} {cy + 20}l{cs} {cs}M{cx + cs} {cy + 20}l{-cs} {cs}" stroke="{BP["grid2"]}" stroke-width=".6"/>'
                 f'<text x="{cx}" y="{cy + 10}" fill="{BP["ink"]}" font-size="12" font-weight="700">Hardened core block</text>')
        o.append(dim_h(cx, cx + cs, cy + cs + 44, f"{core[0] / 1000:.3f} mm"))
        o.append(dim_v(cx + cs + 24, cy + 20, cy + 20 + cs, f"{core[1] / 1000:.3f} mm", side=1))
        o.append(f'<text x="{cx}" y="{cy + cs + 74}" fill="{BP["ink2"]}" font-size="10">{esc(data["frame"]["core_src"]["run"] or "")}</text>')
    # title block
    tx, ty, tw, th = W - 414, Hh - 196, 390, 156
    rows = [("TITLE", "HYDRA-130 OpenFrame chip, MCU build"), ("FROM", f"Yosys, {data['top']}"),
            ("TOOLS", data["sources"]["yosys"].split(" (")[0] + ", " + data["sources"]["sv2v"]),
            ("BLOCKS", f"{len(chip['blocks'])} chip level, {len(tile['blocks'])} in the system tile"),
            ("SCALE", "blocks not to scale; sizes from layout"),
            ("SHEET", "1 of 1, tools/atlas_blueprint.py")]
    o.append(f'<rect x="{tx}" y="{ty}" width="{tw}" height="{th}" fill="{BP["paper"]}" stroke="{BP["ink"]}" stroke-width="1.4"/>')
    for i, (k_, v) in enumerate(rows):
        yy = ty + 26 * i
        o.append(f'<path d="M{tx} {yy}H{tx + tw}" stroke="{BP["ink"]}" stroke-width=".6"/>'
                 f'<text x="{tx + 8}" y="{yy + 17}" fill="{BP["ink2"]}" font-size="9">{k_}</text>'
                 f'<text x="{tx + 70}" y="{yy + 17}" fill="{BP["ink"]}" font-size="11">{esc(v)}</text>')
    o.append(f'<path d="M{tx + 62} {ty}V{ty + th}" stroke="{BP["ink"]}" stroke-width=".6"/>')
    return "".join(o) + "</svg>"


def end_label(path, width):
    """Where the bus width may be written: beside the last segment, nearest the arrow first."""
    pts = re.findall(r"([MHV])\s*(-?[\d.]+)(?:\s+(-?[\d.]+))?", path)
    x = y = 0.0
    seq = []
    for c, a, b in pts:
        if c == "M":
            x, y = float(a), float(b)
        elif c == "H":
            x = float(a)
        else:
            y = float(a)
        seq.append((c, x, y))
    c, x1, y1 = seq[-1]
    x0, y0 = seq[-2][1], seq[-2][2]
    out = []
    if c == "H":
        step = -1 if x1 > x0 else 1
        anc = "end" if x1 > x0 else "start"
        for along in (14, 34, 54, 74, 94, 114):
            for dy in (-4, 12):
                out.append((x1 + step * along, y1 + dy, anc))
    else:
        step = -1 if y1 > y0 else 1
        for along in (12, 30, 48, 66, 84):
            for dx, anc in ((5, "start"), (-5, "end")):
                out.append((x1 + dx, y1 + step * along + 4, anc))
    return [(lx, ly, anc, f"/{width}") for lx, ly, anc in out]


def text_box(x, y, anc, t, fs=10):
    w = len(t) * fs * 0.6
    x0 = x - w / 2 if anc == "middle" else x - w if anc == "end" else x
    return (x0, y - fs * 0.8, x0 + w, y + fs * 0.2)


def segments(paths):
    """Each straight run of each wire as a thin box, so a label is never written across a wire."""
    out = []
    for path in paths:
        x = y = None
        for c, a, b in re.findall(r"([MHV])\s*(-?[\d.]+)(?:\s+(-?[\d.]+))?", path):
            if c == "M":
                x, y = float(a), float(b); continue
            nx, ny = (float(a), y) if c == "H" else (x, float(a))
            out.append((min(x, nx) - 1, min(y, ny) - 1, max(x, nx) + 1, max(y, ny) + 1))
            x, y = nx, ny
    return out


def place_labels(cands, keep_out, wires=()):
    """Pick, for each label, the first place that touches no label already placed, no block and no wire; if none is
    free, the place with the fewest clashes, blocks counting most."""
    placed, out = [], []
    near = lambda a, b, p: a[0] < b[2] + p and b[0] < a[2] + p and a[1] < b[3] + p and b[1] < a[3] + p
    for options in cands:
        best = None
        for lx, ly, anc, t in options:
            bx = text_box(lx, ly, anc, t)
            cost = (10 * sum(near(bx, k, 1) for k in keep_out) + 3 * sum(near(bx, p, 2) for p in placed)
                    + sum(near(bx, w, 0) for w in wires))
            if best is None or cost < best[0]:
                best = (cost, lx, ly, anc, t, bx)
            if cost == 0:
                break
        _, lx, ly, anc, t, bx = best
        placed.append(bx)
        out.append(f'<text x="{lx:.1f}" y="{ly:.1f}" fill="{BP["accent"]}" font-size="10" text-anchor="{anc}">{t}</text>')
    return out


def block(x, y, w, h, b):
    ins = sum(v["w"] for v in b["ports"].values() if v["dir"] == "input")
    outs = sum(v["w"] for v in b["ports"].values() if v["dir"] == "output")
    col = ROLE.get(b.get("role"))
    head = (f'<rect x="{x:.1f}" y="{y:.1f}" width="{w}" height="24" fill="{col}"/>' if col else "")
    ink = "#0b1a2e" if col else BP["ink"]
    sub = b.get("title") or b["module"]
    return (f'<g><rect x="{x:.1f}" y="{y:.1f}" width="{w}" height="{h}" fill="{BP["paper"]}" stroke="{col or BP["ink"]}" stroke-width="1.5"/>'
            + head +
            f'<path d="M{x:.1f} {y + 24:.1f}H{x + w:.1f}" stroke="{col or BP["ink"]}" stroke-width=".7"/>'
            f'<text x="{x + 8:.1f}" y="{y + 16:.1f}" fill="{ink}" font-size="12" font-weight="700">{esc(label(b["inst"]))}</text>'
            f'<text x="{x + 8:.1f}" y="{y + 40:.1f}" fill="{BP["ink"]}" font-size="10">{esc(sub[:24])}</text>'
            + (f'<text x="{x + 8:.1f}" y="{y + 56:.1f}" fill="{BP["ink2"]}" font-size="10">{esc(b["module"][:24])}</text>' if b.get("title") else "")
            + f'<text x="{x + 8:.1f}" y="{y + (88 if b.get("title") else 72):.1f}" fill="{BP["ink2"]}" font-size="10">{len(b["ports"])} ports</text>'
            f'<text x="{x + 8:.1f}" y="{y + (74 if b.get("title") else 56):.1f}" fill="{BP["ink2"]}" font-size="10">in {ins} b · out {outs} b</text></g>')


def dim_h(x0, x1, y, text):
    return (f'<path d="M{x0} {y}H{x1}" stroke="{BP["ink"]}" stroke-width=".8" marker-start="url(#bp-a)" marker-end="url(#bp-a)"/>'
            f'<path d="M{x0} {y - 8}v16M{x1} {y - 8}v16" stroke="{BP["ink"]}" stroke-width=".8"/>'
            f'<text x="{(x0 + x1) / 2}" y="{y - 6}" fill="{BP["ink"]}" font-size="11" text-anchor="middle">{esc(text)}</text>')


def dim_v(x, y0, y1, text, side=-1):
    tx = x + side * 8
    return (f'<path d="M{x} {y0}V{y1}" stroke="{BP["ink"]}" stroke-width=".8" marker-start="url(#bp-a)" marker-end="url(#bp-a)"/>'
            f'<path d="M{x - 8} {y0}h16M{x - 8} {y1}h16" stroke="{BP["ink"]}" stroke-width=".8"/>'
            f'<text x="{tx}" y="{(y0 + y1) / 2}" fill="{BP["ink"]}" font-size="11" text-anchor="middle" '
            f'transform="rotate(-90 {tx} {(y0 + y1) / 2})">{esc(text)}</text>')


def site_svg():
    """The blueprint for the page: the same drawing, sized by the page instead of in pixels."""
    if not OUT.exists():
        return ""
    s = svg(json.loads(OUT.read_text()))
    return re.sub(r'(<svg [^>]*?) width="\d+" height="\d+"', lambda m: m.group(1), s, count=1)


def main():
    check = "--check" in sys.argv
    got, why = elaborate()
    bad = []
    if got:
        data = extract(*got)
        text = json.dumps(data, indent=1) + "\n"
        if check:
            if not OUT.exists() or OUT.read_text() != text:
                bad.append(f"{OUT.relative_to(ROOT)} differs from the elaboration")
        else:
            OUT.write_text(text)
    elif not OUT.exists():
        sys.exit(f"atlas_blueprint: {OUT.relative_to(ROOT)} missing and {why}")
    data = json.loads(OUT.read_text())
    s = svg(data)
    if check:
        if not SVG.exists() or SVG.read_text() != s:
            bad.append(f"{SVG.relative_to(ROOT)} out of date")
    else:
        SVG.write_text(s)
    if bad:
        sys.exit("readme-blueprint: " + "; ".join(bad) + " -- run: python3 tools/atlas_blueprint.py")
    note = "" if got else f" ({why}; checked the figure against {OUT.relative_to(ROOT)} only)"
    print(("readme-blueprint: the blueprint matches the elaborated chip" if check else
           f"atlas_blueprint: {len(data['chip']['blocks'])} chip blocks, {len(data['tile']['blocks'])} tile blocks, "
           f"{len(data['tile']['links'])} tile buses; wrote {OUT.relative_to(ROOT)} and {SVG.relative_to(ROOT)}") + note)


if __name__ == "__main__":
    main()
