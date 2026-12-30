#!/usr/bin/env python3
"""
render_core.py -- a picture of a laid-out OpenFrame core block, read from its DEF.

    ~/ttsetup/venv/bin/python3 tools/render_core.py RUN_DIR   # needs numpy and Pillow; RUN_DIR holds final/def, final/metrics.json

The DEF is read once, line by line (a core's DEF is several hundred megabytes, so
nothing is held but two small rasters):

  - every placed cell is coloured by the RTL block its instance name sits under
    (u_sys.g_real_cpu.u_cpu..., u_sys.u_mom...), with its width from the standard-cell
    LEF; fill, tap and decap cells are left out; the SRAM macros are drawn to their
    LEF size;
  - every routed segment of every signal net is drawn on its metal layer, and the
    power grid (SPECIALNETS) faintly underneath.

As a check on the reading, the routed length summed here is compared with the
router's own figure in metrics.json; a difference over 1% stops the tool.

Writes docs/img/core-layout.png (the two panels; the die is drawn dark in both
themes, like the tile's) and docs/tapeout/core_layout.json (the run, the per-block
counts and areas, the length per layer and the sign-off figures copied from
metrics.json under their own key names). These are pictures and counts of one run,
not a sign-off: the JSON carries the run's open warnings with it.
"""
import glob, hashlib, json, math, os, pathlib, re, sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import atlas_theme as T  # noqa: E402

PDK = sorted(glob.glob(os.path.expanduser(os.environ.get("PDK_ROOT", "~/.ciel") + "/ciel/sky130/versions/*/sky130A")))
SKIP = re.compile(r"__(fill|tapvpwrvgnd|decap|fakediode)|_ef_sc_hd__decap|PHY_|FILLER|TAP_")
# block, label, colour role; first match on the instance name wins
BLOCKS = [
    (r"^u_sys\.g_real_cpu\.", "CPU (Sixfold RV64) and its caches", "cat1"),
    (r"^u_sys\.g_real_ntt\.", "NTT butterflies", "cat3"),
    (r"^u_sys\.g_real_hash\.", "Crypto (SHA-256 and ChaCha20)", "cat5"),
    (r"^u_sys\.g_sboot\.", "Secure boot", "cat8"),
    (r"^u_sys\.g_real_(tpu|simd)\.", "TPU and vector unit (what is left of them)", "cat6"),
    (r"^u_sys\.(u_mom|u_regs|g_abi_v2|u_xbar|u_spi)\.", "Scheduler, registers, ABI v2, crossbar, SPI", "cat2"),
    (r"", "Top level: buffers, antenna diodes, glue", "dim"),
]
NUM = re.compile(r"-?\d+(\.\d+)?|\*")
LAYERS = ["li1", "met1", "met2", "met3", "met4", "met5"]
LAYER_COL = {"li1": T.DIE["li1"], "met1": T.DIE["met1"], "met2": T.DIE["met2"], "met3": T.DIE["met3"],
             "met4": T.DIE["met4"], "met5": "#e08a6a"}
PW = 560                      # panel width in the picture, pixels
SS = 2                        # drawn at twice that, then reduced


def lef_sizes(paths):
    size, cur = {}, None
    for p in paths:
        for line in open(p, errors="replace"):
            t = line.split()
            if len(t) >= 2 and t[0] == "MACRO":
                cur = t[1]
            elif cur and len(t) >= 4 and t[0] == "SIZE":
                size[cur] = (float(t[1]), float(t[3]))
    return size


def font(px, bold=False):
    for f in (glob.glob(str(ROOT) + "/docs/site/fonts/*Sans*" + ("Bold" if bold else "Regular") + "*.ttf") +
              ["/usr/share/fonts/truetype/dejavu/DejaVuSans" + ("-Bold" if bold else "") + ".ttf"]):
        if os.path.exists(f):
            return ImageFont.truetype(f, px)
    return ImageFont.load_default()


def rgb(h):
    h = h.lstrip("#")
    return np.array([int(h[i:i + 2], 16) for i in (0, 2, 4)], dtype=np.float32)


def main(run):
    run = pathlib.Path(run).expanduser()
    def_path = run / "final/def/hydra_mcu_core.def"
    metrics = json.loads((run / "final/metrics.json").read_text())
    if not PDK:
        raise SystemExit("render_core: no sky130A under PDK_ROOT")
    sizes = lef_sizes([f"{PDK[-1]}/libs.ref/sky130_fd_sc_hd/lef/sky130_fd_sc_hd.lef",
                       f"{PDK[-1]}/libs.ref/sky130_fd_sc_hd/lef/sky130_ef_sc_hd.lef"] +
                      glob.glob(f"{PDK[-1]}/libs.ref/sky130_sram_macros/lef/*.lef"))
    rx = [re.compile(b[0]) for b in BLOCKS]
    sha = hashlib.sha256()
    die = dbu = None
    W = H = sc = None
    occ = None                     # per block: placed cell width per pixel
    wires = None                   # per layer: segments crossing each pixel
    power = None
    macros, nblk, ablk = [], [0] * len(BLOCKS), [0.0] * len(BLOCKS)
    parts = [{} for _ in BLOCKS]       # per block: cells under each sub-instance, to say what is in the layout
    length = {l: 0.0 for l in LAYERS}
    sect = None
    with open(def_path, "rb") as fh:
        for raw in fh:
            sha.update(raw)
            line = raw.decode("ascii", "replace")
            t = line.split()
            if not t:
                continue
            if t[0] in ("COMPONENTS", "NETS", "SPECIALNETS", "PINS") and len(t) >= 2 and t[-1] == ";":
                sect = t[0]
                continue
            if t[0] == "END" and len(t) > 1:
                sect = None
                continue
            if t[0] == "UNITS":
                dbu = float(t[3])
            elif t[0] == "DIEAREA":
                die = (float(t[6]) / dbu, float(t[7]) / dbu)
                W, H = PW * SS, round(PW * SS * die[1] / die[0])
                sc = W / die[0]
                occ = np.zeros((len(BLOCKS), H, W), np.float32)
                wires = np.zeros((len(LAYERS), H, W), np.uint16)
                power = np.zeros((H, W), np.uint8)
            elif sect == "COMPONENTS" and t[0] == "-":
                name, cell = t[1], t[2]
                if SKIP.search(cell) or "(" not in t:
                    continue
                i = t.index("(")
                x, y = float(t[i + 1]) / dbu, float(t[i + 2]) / dbu
                w, h = sizes.get(cell, (0.46, 2.72))
                if cell.startswith("sky130_sram"):
                    o = t[i + 4]
                    if o in ("E", "W", "FE", "FW"):
                        w, h = h, w
                    macros.append({"name": name.replace("\\", ""), "cell": cell, "x": x, "y": y, "w": w, "h": h})
                    continue
                k = next(j for j, r in enumerate(rx) if r.search(name))
                nblk[k] += 1
                ablk[k] += w * h
                seg = name.replace("\\", "").split(".")
                if len(seg) > 3:
                    key = ".".join(seg[2:min(len(seg) - 1, 5)])
                    parts[k][key] = parts[k].get(key, 0) + 1
                r = min(H - 1, max(0, int(H - (y + h / 2) * sc)))
                c0, c1 = int(x * sc), (x + w) * sc
                c0 = min(W - 1, c0)
                occ[k, r, c0:max(c0 + 1, int(c1))] += max(w * sc, 0.05)
            elif sect in ("NETS", "SPECIALNETS"):
                _routes(t, sect, dbu, sc, H, W, wires, power, length)
    # the reading against the router's own figure
    total = sum(length[l] for l in LAYERS if l != "li1") + length["li1"]
    ref = metrics.get("route__wirelength")
    if ref and abs(total - ref) / ref > 0.01:
        raise SystemExit(f"render_core: routed length read {total:,.0f} µm, the router reports {ref:,.0f} µm")
    img = _picture(die, occ, wires, power, macros, sc, H, W, nblk, length)
    out = ROOT / "docs/img/core-layout.png"
    img.save(out, optimize=True)
    corners = sorted({k.split("corner:")[1] for k in metrics if "corner:" in k and k.startswith("timing__hold__ws")})
    pick = lambda k: metrics.get(k)  # noqa: E731
    summary = {
        "_comment": "Written by tools/render_core.py from one layout run's DEF and metrics.json. A picture and counts "
                    "of that run, not a tapeout sign-off; the open warnings are listed with it.",
        "run": run.name, "run_dir": str(run).replace(os.path.expanduser("~"), "~"),
        "design": "hydra_mcu_core", "def_sha256": sha.hexdigest(),
        "die_um": list(die), "macros": len(macros),
        "macro_cells": sorted({m["cell"] for m in macros}),
        "macro_list": [{k: (round(v, 2) if isinstance(v, float) else v) for k, v in m.items()} for m in macros],
        "blocks": [{"label": b[1], "role": b[2], "cells": n, "area_mm2": round(a / 1e6, 4),
                    "parts": dict(sorted(pt.items(), key=lambda kv: -kv[1])[:8])}
                   for b, n, a, pt in zip(BLOCKS, nblk, ablk, parts)],
        "routed_um": {l: round(v) for l, v in length.items()}, "routed_total_um": round(total),
        "router_wirelength_um": ref,
        "metrics": {k: pick(k) for k in (
            "design__instance__count", "design__instance__count__stdcell", "design__instance__count__macros",
            "design__instance__utilization", "timing__setup__ws", "timing__hold__ws",
            "magic__drc_error__count", "route__drc_errors", "design__lvs_error__count", "design__xor_difference__count",
            "antenna__violating__nets", "design__max_slew_violation__count", "design__max_cap_violation__count",
            "design__max_fanout_violation__count", "power__total")},
        "hold_ws_ns": {c: pick(f"timing__hold__ws__corner:{c}") for c in corners},
        "setup_ws_ns": {c: pick(f"timing__setup__ws__corner:{c}") for c in corners},
    }
    jout = ROOT / "docs/tapeout/core_layout.json"
    jout.write_text(json.dumps(summary, indent=1) + "\n")
    print(f"render_core: {out.relative_to(ROOT)} ({out.stat().st_size // 1024} KiB), {jout.relative_to(ROOT)}")
    print(f"  {sum(nblk):,} cells in {len(BLOCKS)} groups, {len(macros)} macros; routed {total:,.0f} µm "
          f"against the router's {ref:,.0f} µm")


def _routes(t, sect, dbu, sc, H, W, wires, power, length):
    """One line of NETS or SPECIALNETS: draw each straight piece on its layer."""
    layer, prev, width, i, n, virt = None, None, 0.0, 0, len(t), False
    while i < n:
        tok = t[i]
        if tok in ("ROUTED", "NEW", "FIXED", "COVER", "SHIELD") and i + 1 < n:
            layer, prev, virt = t[i + 1], None, False
            i += 2
            if sect == "SPECIALNETS" and i < n and re.fullmatch(r"\d+", t[i]):
                width = float(t[i]) / dbu
                i += 1
            continue
        if tok == "RECT":                       # a patch, not a wire
            while i < n and t[i] != ")":
                i += 1
            i += 1
            continue
        if tok == "VIRTUAL":
            virt = True
            i += 1
            continue
        if tok == "(" and i + 3 <= n:
            xs, ys = t[i + 1], t[i + 2]
            j = i + 3
            while j < n and t[j] != ")":
                j += 1
            if layer is None or not (NUM.fullmatch(xs) and NUM.fullmatch(ys)):   # a connection: ( inst pin )
                i = j + 1
                continue
            x = prev[0] if xs == "*" and prev else float(xs) / dbu if xs != "*" else None
            y = prev[1] if ys == "*" and prev else float(ys) / dbu if ys != "*" else None
            pt = (x, y) if x is not None and y is not None else None
            if pt and prev and not virt and layer:
                _seg(layer, prev, pt, sect, width, sc, H, W, wires, power, length)
            prev, virt = pt, False
            i = j + 1
            continue
        i += 1


def _seg(layer, a, b, sect, width, sc, H, W, wires, power, length):
    (x0, y0), (x1, y1) = a, b
    if sect == "SPECIALNETS":
        if layer not in ("met4", "met5"):
            return
        h = max(1, int(width * sc))
        r0, r1 = sorted((int(H - y0 * sc), int(H - y1 * sc)))
        c0, c1 = sorted((int(x0 * sc), int(x1 * sc)))
        if x0 == x1:
            c0, c1 = c0 - h // 2, c0 + h - h // 2
        else:
            r0, r1 = r0 - h // 2, r0 + h - h // 2
        power[max(0, r0):min(H, r1 + 1), max(0, c0):min(W, c1 + 1)] = 1
        return
    if layer not in length:
        return
    length[layer] += abs(x1 - x0) + abs(y1 - y0)
    k = LAYERS.index(layer)
    r0, r1 = sorted((min(H - 1, max(0, int(H - y0 * sc))), min(H - 1, max(0, int(H - y1 * sc)))))
    c0, c1 = sorted((min(W - 1, max(0, int(x0 * sc))), min(W - 1, max(0, int(x1 * sc)))))
    wires[k, r0:r1 + 1, c0:c1 + 1] += 1


def _picture(die, occ, wires, power, macros, sc, H, W, nblk, length):
    bg, sub = rgb(T.DARK["bg"]), rgb(T.DIE["substrate"])
    # left: cells by block; each pixel takes the colour of the block with most cell width in it
    tot = occ.sum(0)
    win = occ.argmax(0)
    cols = np.stack([rgb(T.DARK[b[2]] if b[2] in T.DARK else T.DIE.get(b[2], "#888888")) for b in BLOCKS])
    dens = np.clip(tot / 0.8, 0, 1)[..., None]
    left = sub * (1 - dens * 0.92) + cols[win] * dens * 0.92
    # right: wires by layer, added like light, the power grid under them
    right = np.broadcast_to(sub, (H, W, 3)).copy()
    right += power[..., None] * (rgb(T.DIE["power"]) - sub) * 0.8
    for k, l in enumerate(LAYERS):
        a = 1 - np.exp(-wires[k].astype(np.float32) / (2.5 if l in ("li1", "met1") else 1.6))
        right = right * (1 - a[..., None] * 0.55) + rgb(LAYER_COL[l]) * a[..., None] * 0.75
    pan = []
    for arr in (left, right):
        im = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
        d = ImageDraw.Draw(im)
        for m in macros:
            x0, y1 = m["x"] * sc, H - m["y"] * sc
            x1, y0 = x0 + m["w"] * sc, y1 - m["h"] * sc
            if arr is left:
                d.rectangle([x0, y0, x1, y1], fill=tuple(int(v) for v in rgb(T.DARK["memory_t"])),
                            outline=T.DARK["memory"], width=SS * 2)
            else:
                d.rectangle([x0, y0, x1, y1], outline=T.DARK["memory"], width=SS * 2)
        pan.append(im.resize((PW, round(H / SS)), Image.LANCZOS))
    ph = pan[0].height
    left_key = [(T.DARK[b[2]], f"{b[1]}: {n:,} cells") for b, n in zip(BLOCKS, nblk)] + \
               [(T.DARK["memory"], f"SRAM macros: {len(macros)} × {macros[0]['cell'] if macros else ''}")]
    right_key = [(LAYER_COL[l], f"{l}: {length[l] / 1e6:.2f} m of wire") for l in LAYERS if length[l]] + \
                [(T.DIE["power"], "power grid (met4, met5 stripes)"), (T.DARK["memory"], "SRAM macro outlines")]
    rows = max(len(left_key), len(right_key))
    gap, top, side, bot = 40, 54, 20, 52 + rows * 22
    out = Image.new("RGB", (side * 2 + PW * 2 + gap, top + ph + bot), tuple(int(v) for v in bg))
    d = ImageDraw.Draw(out)
    f1, f2 = font(19, True), font(14)
    for k, (im, title) in enumerate(zip(pan, ("Cells, coloured by RTL block", "Routing, coloured by metal layer"))):
        x = side + k * (PW + gap)
        out.paste(im, (x, top))
        d.rectangle([x - 1, top - 1, x + PW, top + ph], outline=T.DARK["line"])
        d.text((x, 16), title, fill=T.DARK["ink"], font=f1)
    for k, key in enumerate((left_key, right_key)):
        x = side + k * (PW + gap)
        for j, (c, txt) in enumerate(key):
            y = top + ph + 16 + j * 22
            d.rectangle([x, y + 3, x + 12, y + 15], fill=c)
            d.text((x + 20, y), txt, fill=T.DARK["ink2"], font=f2)
    # scale bar: 500 µm
    bar = 500 * PW / die[0]
    y = top + ph + 16 + rows * 22 + 18
    d.line([(side, y), (side + bar, y)], fill=T.DARK["ink2"], width=2)
    for xx in (side, side + bar):
        d.line([(xx, y - 5), (xx, y + 5)], fill=T.DARK["ink2"], width=2)
    d.text((side + bar + 10, y - 9), f"500 µm · die {die[0] / 1000:g} × {die[1] / 1000:g} mm", fill=T.DARK["ink2"], font=f2)
    return out


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    main(sys.argv[1])
