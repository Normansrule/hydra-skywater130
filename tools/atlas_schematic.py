"""The atlas page's chip schematic: the OpenFrame chip's top level drawn the way a
KiCad schematic sheet is drawn (a sheet frame with zone letters and numbers, a
title block, reference designators, pins with numbers, global net labels, buses
with bus entries, no-connect marks, power symbols and numbered notes).

Nothing here is drawn from memory. The pad plan is read from the comment block
of sky130/rtl/hydra_openframe_top.sv (and the parser fails if that table and the
localparams disagree), the system tile's parameters from the instance in
sky130/rtl/hydra_mcu_core.sv, the I2C address from the top, and supplies and
macros from docs/tapeout/facts.json. It is a drawing of the RTL's top-level
connections, not of a printed-circuit board, and says so on the sheet.
"""
import hashlib
import html
import json
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
TOP = ROOT / "sky130/rtl/hydra_openframe_top.sv"
MCU = ROOT / "sky130/rtl/hydra_mcu_core.sv"
FACTS = ROOT / "docs/tapeout/facts.json"
W, H = 2060, 1320
CH = 6.1          # width of one 10px monospace character, for label flags


def esc(s):
    return html.escape(str(s), quote=True)


# ---------------------------------------------------------------------------
# sources

def pad_plan():
    """[(first, last, name, description)] from the PAD PLAN comment, checked against the localparams."""
    src = TOP.read_text()
    block = src.split("PAD PLAN", 1)[1].split("Every pad has a function", 1)[0]
    rows, last = [], None
    for ln in block.splitlines():
        m = re.match(r"\s*\*\s+(\d+)(?:-(\d+))?\s+(\S+)\s+(.*)$", ln)
        if m:
            last = [int(m[1]), int(m[2] or m[1]), m[3], m[4].strip()]
            rows.append(last)
        elif last and re.match(r"\s*\*\s{10,}\S", ln):
            last[3] += " " + ln.split("*", 1)[1].strip()
    lp = {k: int(v) for k, v in re.findall(r"localparam int (P_\w+)\s*=\s*(\d+);", src)}
    first = {r[2]: r[0] for r in rows}
    want = {"clk": lp.get("P_CLK"), "rst_n": lp.get("P_RSTN"), "connect": lp.get("P_CONN"), "ui_in[7:0]": lp.get("P_FIRST")}
    bad = [k for k, v in want.items() if first.get(k) != v]
    if bad or rows[-1][1] != 43:
        raise SystemExit(f"atlas_schematic: the pad plan comment in {TOP.name} disagrees with its localparams: {bad}")
    return rows


def sys_params():
    src = MCU.read_text()
    blk = src.split("hydra_sys_tile #(", 1)[1].split(") u_sys", 1)[0]
    return {k: v.strip() for k, v in re.findall(r"\.(\w+)\(([^()]*)\)", blk)}


SLOT = {"CPU": "CPU", "SIMD": "vector", "TPU": "TPU", "NTT": "NTT", "CRYPTO": "SHA-256", "GPU": "GPU"}


def chip_engines():
    """Names of the chip's slots that hold a real engine, and of those that do not, from its parameters."""
    p = sys_params()
    n = int(re.sub(r"\D", "", p.get("NENG", "5")) or 5)
    names = list(SLOT)[:n]
    real = [SLOT[e] for e in names if p.get(e + "_ENGINE", "0") != "0"]
    return real, ["crypto" if e == "CRYPTO" else SLOT[e] for e in names if SLOT[e] not in real], n


def sram_macros():
    """2 KiB SRAM macros the chip's RTL places, per owner."""
    p = sys_params()
    out = {}
    if p.get("CPU_SRAM", "0") != "0":
        out["CPU"] = int(p["CPU_MEM_BYTES"]) // 2048
    src = (ROOT / "sys/rtl/hydra_sys_tile.sv").read_text()
    for owner, param, mod in (("GPU", "GPU_BANK", "hydra_engine_gpu"), ("SHA-256", "CRYPTO_BANK", "hydra_engine_hash")):
        if p.get(param, "0") == "1":
            m = re.search(mod + r" #\([^;]*?\.AW\((\d+)\)", src)
            if not m:
                raise SystemExit(f"atlas_schematic: {param} is set but {mod}'s AW is not where it was")
            out[owner] = (1 << int(m[1])) // 512
    return out


def core_run_note():
    """Empty when the recorded core layout run is of today's core, else the sentence that says it is not.
    The run and the RTL are compared by what both state: the number of SRAM macros."""
    of = facts().get("openframe_core", {}).get("additional IP inside the core")
    m = of and re.match(r"(\d+) x sky130_sram", str(of["value"]))
    now = sum(sram_macros().values())
    if not m or int(m[1]) == now:
        return ""
    return (f"That run is of an earlier core with {m[1]} memory macros. Today's has {now}, so these figures "
            "do not cover the engines added since.")


def i2c_addr():
    m = re.search(r"hydra_i2c_gpio #\(\.ADDR\(7'h([0-9A-Fa-f]+)\)", TOP.read_text())
    return "0x" + m[1].upper() if m else "?"


def cpu_drives_gpio():
    """True once the CPU can set the direction of its own pins, not only drive LEDs."""
    return "cpu_gpio_oe" in TOP.read_text()


def facts():
    f = json.loads(FACTS.read_text())["targets"]
    return {t: {x["name"]: x for x in v["facts"]} for t, v in f.items()}


# ---------------------------------------------------------------------------
# drawing primitives, KiCad's vocabulary

class Sheet:
    def __init__(self):
        self.o = []

    def add(self, s):
        self.o.append(s)

    def wire(self, pts, net=None, bus=False):
        d = "M" + " L".join(f"{x} {y}" for x, y in pts)
        n = f' data-net="{esc(net)}"' if net else ""
        self.add(f'<path class="{"sb" if bus else "sw"}"{n} d="{d}"/>')

    def junction(self, x, y, net=None):
        n = f' data-net="{esc(net)}"' if net else ""
        self.add(f'<circle class="jn"{n} cx="{x}" cy="{y}" r="3.2"/>')

    def nc(self, x, y):
        self.add(f'<path class="nc" d="M{x-5} {y-5} L{x+5} {y+5} M{x+5} {y-5} L{x-5} {y+5}"/>')

    def glabel(self, x, y, net, side, shape="bidir"):
        """A global label whose point touches (x, y); side 'R' grows rightwards, 'L' leftwards."""
        w = len(net) * CH + 16
        h = 8
        if side == "R":
            pts = [(x, y), (x + 8, y - h), (x + w, y - h), (x + w, y + h), (x + 8, y + h)]
            tx, anc = x + 11, "start"
        else:
            pts = [(x, y), (x - 8, y - h), (x - w, y - h), (x - w, y + h), (x - 8, y + h)]
            tx, anc = x - 11, "end"
        p = " ".join(f"{a:.1f},{b}" for a, b in pts)
        self.add(f'<g class="gl" data-net="{esc(net)}"><polygon points="{p}"/>'
                 f'<text x="{tx:.1f}" y="{y + 3.5}" text-anchor="{anc}">{esc(net)}</text></g>')
        return w

    def text(self, x, y, s, cls="tx", anchor="start"):
        self.add(f'<text class="{cls}" x="{x}" y="{y}" text-anchor="{anchor}">{esc(s)}</text>')

    def box(self, x, y, w, h, ref, value, desc=(), kind="ic"):
        self.add(f'<g class="sym {kind}" data-ref="{esc(ref)}"><rect x="{x}" y="{y}" width="{w}" height="{h}"/></g>')
        self.text(x, y - 7, ref, "ref")
        self.text(x + len(ref) * 8 + 14, y - 7, value, "val")
        for i, d in enumerate(desc):
            self.text(x, y + h + 15 + i * 13, d, "dsc")

    def pin(self, x, y, side, name, net=None, num=None, ln=20, bus=False, label=True, nc=False):
        """A pin on a box edge at (x, y): side 'L' points left, 'R' right. Then its net label."""
        x2 = x - ln if side == "L" else x + ln
        n = f' data-net="{esc(net)}"' if net else ""
        self.add(f'<path class="{"pb" if bus else "pp"}"{n} d="M{x} {y} L{x2} {y}"/>')
        tx = x + 5 if side == "L" else x - 5
        self.text(tx, y + 3.5, name, "pn", "start" if side == "L" else "end")
        if num is not None:
            self.text((x + x2) / 2, y - 3, num, "pnum", "middle")
        if nc:
            self.nc(x2, y)
        elif net and label:
            self.glabel(x2, y, net, side)
        return x2


def gate_and3(S, x, y, nets, out):
    """An AND gate, inputs at y-20, y, y+20 on the left edge x, output at the right."""
    S.add(f'<path class="sym-g" d="M{x} {y-32} L{x+30} {y-32} A32 32 0 0 1 {x+30} {y+32} L{x} {y+32} Z"/>')
    for i, n in enumerate(nets):
        yy = y - 20 + 20 * i
        S.add(f'<path class="pp" data-net="{esc(n)}" d="M{x} {yy} L{x-20} {yy}"/>')
        S.glabel(x - 20, yy, n, "L")
    S.add(f'<path class="pp" data-net="{esc(out)}" d="M{x+62} {y} L{x+80} {y}"/>')
    S.text(x + 14, y + 50, "U9  &", "ref")


def power(S, x, y, name, volts, up=True):
    if up:
        S.add(f'<g class="pwr"><path d="M{x} {y} L{x} {y-18} M{x-10} {y-18} L{x+10} {y-18} M{x} {y-18} L{x} {y-28}"/></g>')
        S.text(x, y - 34, name, "pwn", "middle")
        S.text(x, y - 46, volts, "pwv", "middle")
    else:
        S.add(f'<g class="pwr"><path d="M{x} {y} L{x} {y+14} M{x-12} {y+14} L{x+12} {y+14} M{x-7} {y+19} L{x+7} {y+19} M{x-3} {y+24} L{x+3} {y+24}"/></g>')
        S.text(x, y + 40, name, "pwn", "middle")


# ---------------------------------------------------------------------------

def frame(S):
    """The sheet border with zone numbers and letters."""
    S.add(f'<rect class="frm" x="10" y="10" width="{W-20}" height="{H-20}"/><rect class="frm" x="30" y="30" width="{W-60}" height="{H-60}"/>')
    for i in range(8):
        x = 30 + (W - 60) * (i + .5) / 8
        S.text(x, 24, str(i + 1), "zn", "middle")
        S.text(x, H - 15, str(i + 1), "zn", "middle")
        if i:
            xx = 30 + (W - 60) * i / 8
            S.add(f'<path class="frm" d="M{xx} 10 L{xx} 30 M{xx} {H-30} L{xx} {H-10}"/>')
    for i in range(6):
        y = 30 + (H - 60) * (i + .5) / 6
        S.text(20, y + 4, "ABCDEF"[i], "zn", "middle")
        S.text(W - 20, y + 4, "ABCDEF"[i], "zn", "middle")
        if i:
            yy = 30 + (H - 60) * i / 6
            S.add(f'<path class="frm" d="M10 {yy} L30 {yy} M{W-30} {yy} L{W-10} {yy}"/>')



def title_block(S, head, title, sha, sheet):
    tbx, tby, tbw, tbh = W - 450, H - 140, 420, 110
    S.add(f'<rect class="tb" x="{tbx}" y="{tby}" width="{tbw}" height="{tbh}"/>'
          f'<path class="tb" d="M{tbx} {tby+30} L{tbx+tbw} {tby+30} M{tbx} {tby+60} L{tbx+tbw} {tby+60} M{tbx} {tby+85} L{tbx+tbw} {tby+85} M{tbx+280} {tby+60} L{tbx+280} {tby+tbh}"/>')
    S.text(tbx + 8, tby + 21, head, "tt")
    S.text(tbx + 8, tby + 50, title, "tbt")
    S.text(tbx + 8, tby + 77, f"Source sha256 {sha}…", "tbt")
    S.text(tbx + 8, tby + 102, "Drawn by tools/atlas_schematic.py", "tbt")
    S.text(tbx + 288, tby + 77, "Size: A2", "tbt")
    S.text(tbx + 288, tby + 102, f"Sheet: {sheet}", "tbt")


def build():
    pads = pad_plan()
    P = sys_params()
    F = facts()
    of, tt = F["openframe_core"], F["tt_tile"]
    S = Sheet()
    frame(S)

    # ---- J1: the OpenFrame padframe, 44 pads -------------------------------
    y0, pitch = 110, 20
    py = lambda i: y0 + i * pitch
    S.box(70, 90, 120, 44 * pitch + 10, "J1", "OpenFrame padframe, 44 GPIO pads",
          ("sky130_ef_io__gpiov2_pad_wrapped,", f'{of["I/O pad pitch (most common centre-to-centre spacing)"]["value"]:g} µm pitch; '
           f'VDDIO {of["I/O pad supply (VDDIO)"]["value"]:g} V'), "conn")
    alias = {}
    for a, b, name, desc in pads:
        for i in range(a, b + 1):
            if a == b:
                alias[i] = name
            else:
                base = re.sub(r"\[.*", "", name)
                alias[i] = f"{base}[{i - a}]"
    for k, v in {3: "SCK", 4: "COPI", 5: "CSn", 11: "CIPO"}.items():
        alias[k] += " " + v
    for i in range(44):
        y = py(i)
        S.add(f'<path class="pp" data-net="GPIO[{i}]" d="M190 {y} L220 {y}"/>')
        S.text(186, y + 3.5, alias[i], "pn", "end")
        S.text(205, y - 3, str(i), "pnum", "middle")
    # single pads to global labels
    for i, net in ((0, "CLK"), (1, "GPIO_IN[1]"), (2, "GPIO_IN[2]"), (27, "GPIO_IN[27]"), (28, "GPIO_IN[28]")):
        S.wire([(220, py(i)), (240, py(i))], net)
        S.glabel(240, py(i), net, "R")
    # two buses with bus entries
    for a, b, net in ((3, 26, "GPIO_IN[26:3]"), (29, 43, "GPIO_IN[43:29]")):
        for i in range(a, b + 1):
            S.add(f'<path class="be" d="M220 {py(i)} L240 {py(i)} L250 {py(i)-10}"/>')
        S.wire([(250, py(a) - 10), (250, py(b) - 10)], net, bus=True)
        ym = py((a + b) // 2) - 10
        S.wire([(250, ym), (300, ym)], net, bus=True)
        S.glabel(300, ym, net, "R")

    # ---- J2: the harness signals the wrapper receives ----------------------
    S.box(70, 1030, 120, 150, "J2", "OpenFrame harness signals", ("porb_h, por_l, resetb_h, gpio_in_h and the loop-", "back ties are consumed as _unused: no connect"), "conn")
    for k, (nm, net, ncp) in enumerate((("porb_l", "PORB_L", False), ("resetb_l", "RESETB_L", False), ("mask_rev[31:0]", "MASK_REV[31:0]", False),
                                        ("porb_h", None, True), ("resetb_h", None, True), ("gpio_loopback", None, True))):
        S.pin(190, 1050 + 22 * k, "R", nm, net, ln=30, bus="[" in nm, nc=ncp)

    # ---- column 2: reset, straps, release, GPIO owner, pad control ----------
    X2, W2 = 580, 170
    gate_and3(S, 470, 170, ("GPIO_IN[1]", "PORB_L", "RESETB_L"), "ARST_N")
    S.wire([(550, 170), (X2 - 20, 170)], "ARST_N")
    S.box(X2, 110, W2, 120, "U1", "hydra_rst_sync", ("async assert, two-flop sync release",))
    S.pin(X2, 130, "L", "clk", "CLK")
    S.pin(X2, 170, "L", "arst_n", "ARST_N", label=False)
    S.text(536, 164, "ARST_N", "lbl")
    S.pin(X2, 190, "L", "scan_mode", None)
    S.text(X2 - 24, 194, "0", "tie", "end")
    S.pin(X2, 210, "L", "scan_rst_n", None)
    S.text(X2 - 24, 214, "1", "tie", "end")
    S.pin(X2 + W2, 170, "R", "rst_n", "RST_N")

    S.box(X2, 300, W2, 100, "U5", "connect strap (always_ff)", ("after 8 clocks samples CONNECT once,", "then pulses cfg_we and cfg_lock"))
    S.pin(X2, 320, "L", "clk", "CLK")
    S.pin(X2, 340, "L", "rst_n", "RST_N")
    S.pin(X2, 370, "L", "connect", "GPIO_IN[2]")
    S.pin(X2 + W2, 330, "R", "cfg_we", "CFG_WE")
    S.pin(X2 + W2, 360, "R", "cfg_lock", "CFG_LOCK")

    S.box(X2, 470, W2, 90, "U6", "tile reset release", ("counts 3 clocks after the lock;", "output is a flip-flop (v73)"))
    S.pin(X2, 490, "L", "clk", "CLK")
    S.pin(X2, 510, "L", "rst_n", "RST_N")
    S.pin(X2, 540, "L", "locked", "PADMUX_LOCKED")
    S.pin(X2 + W2, 510, "R", "tile_rst_n", "TILE_RST_N")

    S.box(X2, 630, W2, 130, "U7", "GPIO owner mux", ("OWNER[0]: pad 29 = CPU UART TX;", "OWNER[1]: pads 30-43 = CPU " + ("GPIO" if cpu_drives_gpio() else "LEDS")))
    S.pin(X2, 650, "L", "owner", "OWNER[1:0]", bus=True)
    S.pin(X2, 675, "L", "uart_tx", "CPU_UART_TX")
    S.pin(X2, 700, "L", "cpu_gpio", "CPU_GPIO_OUT[15:0]", bus=True)
    S.pin(X2, 725, "L", "gpio_o", "I2C_GPIO_OUT[14:0]", bus=True)
    S.pin(X2, 745, "L", "gpio_e", "I2C_GPIO_OE[14:0]", bus=True)
    S.pin(X2 + W2, 675, "R", "gpio_drv", "GPIO_DRV[14:0]", bus=True)
    S.pin(X2 + W2, 725, "R", "gpio_e_w", "GPIO_EN[14:0]", bus=True)

    S.box(X2, 830, W2, 140, "U8", "pad control", ("oeb active low; SDA only ever drives 0;", "dm 110 driving, 001 receiving: NOT yet", "checked against the OpenFrame guide"))
    S.pin(X2, 850, "L", "pad_out", "PAD_OUT[23:0]", bus=True)
    S.pin(X2, 870, "L", "pad_oe", "PAD_OE[23:0]", bus=True)
    S.pin(X2, 895, "L", "gpio_drv", "GPIO_DRV[14:0]", bus=True)
    S.pin(X2, 915, "L", "gpio_en", "GPIO_EN[14:0]", bus=True)
    S.pin(X2, 945, "L", "sda_oe", "SDA_OE")
    S.pin(X2 + W2, 850, "R", "gpio_out", "GPIO_OUT[43:0]", bus=True)
    S.pin(X2 + W2, 875, "R", "gpio_oeb", "GPIO_OEB[43:0]", bus=True)
    S.pin(X2 + W2, 900, "R", "gpio_dm", "GPIO_DM[2:0]", bus=True)
    S.pin(X2 + W2, 925, "R", "inp_dis", "INP_DIS = 0")

    # ---- column 3: pad multiplexer and I2C target ---------------------------
    X3, W3 = 1100, 170
    S.box(X3, 110, W3, 290, "U2", "hydra_padmux", ("NPAD 24, NALT 2, SELW 1: alternative 0 is", "inert, 1 is the tile; proved, 8/8 mutations"))
    S.pin(X3, 130, "L", "pad_in", "GPIO_IN[26:3]", bus=True)
    S.pin(X3, 180, "L", "clk", "CLK")
    S.pin(X3, 200, "L", "rst_n", "RST_N")
    S.pin(X3, 240, "L", "cfg_we", "CFG_WE")
    S.pin(X3, 260, "L", "cfg_lock", "CFG_LOCK")
    S.pin(X3, 285, "L", "cfg_sel", None)
    S.text(X3 - 24, 289, "all 1", "tie", "end")
    S.pin(X3, 340, "L", "pad_out", "PAD_OUT[23:0]", bus=True)
    S.pin(X3, 365, "L", "pad_oe", "PAD_OE[23:0]", bus=True)
    S.pin(X3 + W3, 130, "R", "alt_in · ui", "UI_IN[7:0]", bus=True)
    S.pin(X3 + W3, 150, "R", "alt_in · uio", "UIO_IN[7:0]", bus=True)
    S.pin(X3 + W3, 180, "R", "alt_out · uo", "UO_OUT[7:0]", bus=True)
    S.pin(X3 + W3, 200, "R", "alt_out · uio", "UIO_OUT[7:0]", bus=True)
    S.pin(X3 + W3, 220, "R", "alt_oe · uio", "UIO_OE[7:0]", bus=True)
    S.pin(X3 + W3, 260, "R", "locked_q", "PADMUX_LOCKED")
    S.pin(X3 + W3, 300, "R", "sel_q", None, bus=True, nc=True)

    addr = i2c_addr()
    S.box(X3, 480, W3, 240, "U4", "hydra_i2c_gpio", (f"I2C target at {addr}; 15 GPIO; host memory", "bus into the system tile (HOST_BUS)"))
    S.pin(X3, 500, "L", "scl_i", "GPIO_IN[27]")
    S.pin(X3, 520, "L", "sda_i", "GPIO_IN[28]")
    S.pin(X3, 545, "L", "gpio_in", "GPIO_IN[43:29]", bus=True)
    S.pin(X3, 570, "L", "mask_rev", "MASK_REV[31:0]", bus=True)
    S.pin(X3, 600, "L", "clk", "CLK")
    S.pin(X3, 620, "L", "rst_n", "RST_N")
    S.pin(X3, 680, "L", "bus_rdata", "MEM_RDATA[31:0]", bus=True)
    S.pin(X3 + W3, 500, "R", "sda_oe", "SDA_OE")
    S.pin(X3 + W3, 525, "R", "gpio_out", "I2C_GPIO_OUT[14:0]", bus=True)
    S.pin(X3 + W3, 545, "R", "gpio_oe", "I2C_GPIO_OE[14:0]", bus=True)
    S.pin(X3 + W3, 570, "R", "owner", "OWNER[1:0]", bus=True)
    S.pin(X3 + W3, 610, "R", "bus_we", "MEM_WE")
    S.pin(X3 + W3, 630, "R", "bus_bank", "MEM_BANK[1:0]", bus=True)
    S.pin(X3 + W3, 650, "R", "bus_addr", "MEM_ADDR[15:0]", bus=True)
    S.pin(X3 + W3, 670, "R", "bus_wdata", "MEM_WDATA[31:0]", bus=True)

    # ---- column 4: the system tile as a hierarchical sheet -------------------
    X4, W4 = 1580, 250
    S.add(f'<g class="hsheet" data-ref="U3" data-goto="2"><rect x="{X4}" y="110" width="{W4}" height="640"/></g>')
    S.text(X4, 96, "Sheet: u_sys (MCU = 1 build) → sheet 2", "ref")
    S.text(X4, 750 + 16, "File: sys/rtl/hydra_sys_tile.sv", "dsc")
    S.text(X4, 750 + 29, "MCU = 0 places hydra_mom_pins, the Tiny Tapeout tile, here", "dsc")
    left = (("clk", "CLK", 130), ("rst_n", "TILE_RST_N", 150), ("ui_in", "UI_IN[7:0]", 180), ("uio_in", "UIO_IN[7:0]", 200),
            ("mem_we", "MEM_WE", 230), ("mem_bank", "MEM_BANK[1:0]", 250), ("mem_addr", "MEM_ADDR[15:0]", 270),
            ("mem_wdata", "MEM_WDATA[31:0]", 290), ("cpu_gpio_in", "GPIO_IN[43:29]", 320))
    for nm, net, y in left:
        S.pin(X4, y, "L", nm, net, bus="[" in net)
    right = (("uo_out", "UO_OUT[7:0]", 180), ("uio_out", "UIO_OUT[7:0]", 200), ("uio_oe", "UIO_OE[7:0]", 220),
             ("mem_rdata", "MEM_RDATA[31:0]", 260), ("cpu_uart_tx", "CPU_UART_TX", 290), ("cpu_gpio_out", "CPU_GPIO_OUT[15:0]", 310))
    for nm, net, y in right:
        S.pin(X4 + W4, y, "R", nm, net, bus="[" in net)
    for nm, y in (("mem_refused", 340), ("dbg_*", 360)):
        S.pin(X4 + W4, y, "R", nm, None, nc=True)
    # what the sheet holds, from the instance's own parameters
    on = lambda k: P.get(k, "0") not in ("0", "", None)
    neng = P.get("NENG", "5")
    gpu = on("GPU_ENGINE") and int(re.sub(r"\D", "", neng) or 0) > 5
    rows = [("MOM scheduler", f"NENG {neng}, ABI v2" if on("ABI_V2") else f"NENG {neng}", True),
            ("0 · CPU", f"Sixfold RV64, {int(P.get('CPU_MEM_BYTES', '0')) // 1024} KiB, {P.get('CPU_CACHE_SETS', '?')}-set caches" if on("CPU_ENGINE") else "latency model", on("CPU_ENGINE")),
            ("   secure boot", "SHA-256 vs BOOT_GOLDEN" if on("SECURE_BOOT") else "off", on("SECURE_BOOT")),
            ("   SRAM", " + ".join(f"{v} {k}" for k, v in sram_macros().items()) + " × 2 KiB macros" if on("CPU_SRAM") else "model", on("CPU_SRAM")),
            ("1 · vector unit", "4 lanes" if on("SIMD_ENGINE") else "latency model", on("SIMD_ENGINE")),
            ("2 · systolic array", "4×4 INT8" if on("TPU_ENGINE") else "latency model", on("TPU_ENGINE")),
            ("3 · butterflies", "NTT, INT8 GEMM" if on("NTT_ENGINE") else "latency model", on("NTT_ENGINE")),
            ("4 · crypto", "SHA-256, no cipher" if on("CRYPTO_ENGINE") else "latency model", on("CRYPTO_ENGINE")),
            ("5 · GPU", "Pixelstorm, 2 processors" if gpu else "not in this build: planned", gpu)]
    for k, (a, b, real) in enumerate(rows):
        y = 400 + k * 36
        S.add(f'<g class="blk {"on" if real else "off"}"><rect x="{X4 + 14}" y="{y}" width="{W4 - 28}" height="30" rx="3"/></g>')
        S.text(X4 + 22, y + 13, a, "bn")
        S.text(X4 + 22, y + 25, b, "bd")
    S.text(X4 + 14, 392, "Inside (from the instance's parameters):", "dsc")

    # ---- power -------------------------------------------------------------
    S.text(1580, 860, "Power (PDK values; pads and POR are the harness's)", "ref")
    for k, (n, v, up) in enumerate((("VDDIO", f'{of["I/O pad supply (VDDIO)"]["value"]:g} V', True),
                                    ("VCCD", f'{of["I/O pad core-side supply (VCCD)"]["value"]:g} V', True),
                                    ("VPWR", f'{of["core supply (standard cells VPWR)"]["value"]:g} V', True),
                                    ("VGND", "", False), ("VSS", "", False))):
        x = 1620 + k * 82
        y = 960 if up else 930
        power(S, x, y, n, v, up)
        S.wire([(x, y), (x, 940 if up else 930)], n)
    S.text(1580, 1010, "Core macro: vccd1 / vssd1 (USE_POWER_PINS)", "dsc")

    # ---- notes -------------------------------------------------------------
    notes = ["1. Drawn from the RTL top level (sky130/rtl/hydra_openframe_top.sv), not from a printed-circuit board.",
             "   The pad plan and the system tile's contents are parsed from the source each time the site is built.",
             "2. Bring-up order: U5 connects the pads only if CONNECT is 1, then locks; U6 releases the tile three",
             "   clocks later, so the tile samples its personality straps from real pins (tb_openframe caught this).",
             "3. Reset leaves every pad an input. A board with a wiring fault can hold CONNECT low and probe the pads.",
             "4. The drive-mode codes in U8 follow the Caravel convention and are unverified against silicon.",
             f'5. The core block was placed and routed once ({of["die width x height"]["value"]} µm, run pnr10): DRC {of["Magic DRC"]["value"]}, '
             f'LVS {of["LVS errors"]["value"]}, slew {of["max slew violations, all corners"]["value"]:,},',
             f'   capacitance {of["max capacitance violations, all corners"]["value"]:,}, fanout {of["max fanout violations, all corners"]["value"]:,} warnings. '
             "The whole chip has never been hardened."]
    if core_run_note():
        notes.append("   " + core_run_note())
    for k, n in enumerate(notes):
        S.text(400, 1060 + k * 17, n, "note")

    title_block(S, "HYDRA-130 · OpenFrame chip, top level", "Title: openframe_project_wrapper (sky130A, 130 nm)",
                hashlib.sha256(TOP.read_bytes()).hexdigest()[:12], "1/2")
    return S


def site_svg():
    S = build()
    return (f'<svg class="sch" viewBox="0 0 {W} {H}" role="img" aria-labelledby="sch-t sch-d">'
            '<title id="sch-t">Schematic of the OpenFrame chip top level</title>'
            '<desc id="sch-d">The 44-pad padframe J1, reset synchroniser U1, connect strap U5, tile reset release U6, '
            'GPIO owner mux U7, pad control U8, pad multiplexer U2, I2C target U4 and the system tile sheet u_sys, joined '
            'by named nets. The netlist below is the text version.</desc>' + "".join(S.o) + "</svg>")


def netlist_table():
    """The text version: each pad, its RTL name and description."""
    rows = "".join(f"<tr><td>{a if a == b else f'{a}–{b}'}</td><td><code>{esc(n)}</code></td><td>{esc(d)}</td></tr>" for a, b, n, d in pad_plan())
    return ('<details class="sch-text"><summary>Text version: the pad plan and every net</summary>'
            '<table class="rv-t"><thead><tr><th>Pad</th><th>RTL name</th><th>Function</th></tr></thead><tbody>' + rows +
            '</tbody></table><p>Nets between blocks: CLK (pad 0) clocks every block. GPIO_IN[1] AND PORB_L AND RESETB_L gives '
            'ARST_N, which U1 synchronises to RST_N. U5 samples CONNECT (pad 2) eight clocks after reset and drives CFG_WE and '
            'CFG_LOCK into U2. U2 reports PADMUX_LOCKED, and U6 then releases TILE_RST_N three clocks later. U2 passes pads 3 to 26 to '
            'UI_IN, UO_OUT and UIO of the system tile. U4 is the I2C target on pads 27 and 28, owns GPIO 29 to 43 and drives the '
            'host memory bus (MEM_WE, MEM_BANK, MEM_ADDR, MEM_WDATA, MEM_RDATA). U7 hands pad 29 to the CPU UART and pads 30 to 43 to its '
            'LEDS register when OWNER says so. U8 makes each pad\'s output, output enable and drive mode.</p></details>')


CSS = r"""
.sch-fig{margin:var(--sp-3) 0;overflow:auto;border-radius:12px;border:1px solid var(--line);background:var(--sch-bg);max-height:min(88vh,1100px)}
.sch{display:block;width:100%;height:auto;min-width:1100px}
.sch-fig.zoom .sch{width:2060px;max-width:none}
:root{--sch-bg:#f7f4e8;--sch-wire:#1a7a3a;--sch-bus:#1d4fa8;--sch-sym:#8a1d1d;--sch-fill:#fffbe3;--sch-txt:#1c2b5a;--sch-ref:#7a5a00;--sch-gl:#7a1f6a;--sch-frame:#8a1d1d;--sch-dim:#6b6b6b;--sch-hl:#e36b00}
[data-theme=dark]{--sch-bg:#14181d;--sch-wire:#3fc46a;--sch-bus:#5b9cff;--sch-sym:#e2746a;--sch-fill:#221e1a;--sch-txt:#c9d3ec;--sch-ref:#e0c060;--sch-gl:#d985c8;--sch-frame:#7a4a46;--sch-dim:#8c96a6;--sch-hl:#ffb347}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]){--sch-bg:#14181d;--sch-wire:#3fc46a;--sch-bus:#5b9cff;--sch-sym:#e2746a;--sch-fill:#221e1a;--sch-txt:#c9d3ec;--sch-ref:#e0c060;--sch-gl:#d985c8;--sch-frame:#7a4a46;--sch-dim:#8c96a6;--sch-hl:#ffb347}}
.sch text{font-family:var(--mono);fill:var(--sch-txt);font-size:10px}
.sch .frm,.sch .tb{fill:none;stroke:var(--sch-frame);stroke-width:1.2}
.sch .zn{fill:var(--sch-frame);font-size:12px}
.sch .sym rect,.sch .sym-g{fill:var(--sch-fill);stroke:var(--sch-sym);stroke-width:2}
.sch .hsheet rect{fill:none;stroke:var(--sch-gl);stroke-width:2;stroke-dasharray:0}
.sch .blk rect{fill:var(--sch-fill);stroke:var(--sch-sym);stroke-width:1}
.sch .gen-off rect{fill:none;stroke-dasharray:7 5;stroke:var(--sch-dim)}
.sch .gen-off~text{opacity:.9}
.sch [data-goto]{cursor:pointer}.sch [data-goto]:hover rect{stroke-width:3.5}
.sch-tabs{display:flex;gap:6px;margin:var(--sp-2) 0 0}
.sch-tabs button{font:600 var(--fs-1) var(--sans);color:var(--ink2);background:transparent;border:1px solid var(--line);border-bottom:none;border-radius:10px 10px 0 0;min-height:38px;padding:0 16px;cursor:pointer}
.sch-tabs button[aria-selected="true"]{color:var(--ink);background:var(--sch-bg)}
.sch-sheet[hidden]{display:none}
.sch .blk.off rect{fill:none;stroke-dasharray:4 4;stroke:var(--sch-dim)}
.sch .blk.off text{fill:var(--sch-dim)}
.sch .bn{font-weight:700}.sch .bd{font-size:9.5px}
.sch .pp,.sch .pb{stroke:var(--sch-sym);stroke-width:1.4}
.sch .pb{stroke-width:2.4}
.sch .sw{fill:none;stroke:var(--sch-wire);stroke-width:1.6}
.sch .sb,.sch .be{fill:none;stroke:var(--sch-bus);stroke-width:3}
.sch .be{stroke-width:1.6}
.sch .jn{fill:var(--sch-wire)}
.sch .nc{stroke:var(--sch-bus);stroke-width:1.6}
.sch .gl polygon{fill:none;stroke:var(--sch-gl);stroke-width:1.2}
.sch .gl text{fill:var(--sch-gl)}
.sch .pn{fill:var(--sch-sym)}
.sch .pnum{font-size:8.5px;fill:var(--sch-dim)}
.sch .ref{fill:var(--sch-ref);font-size:12px;font-weight:700}
.sch .val{fill:var(--sch-ref);font-size:11px}
.sch .dsc{fill:var(--sch-dim);font-size:10px}
.sch .tie,.sch .lbl{fill:var(--sch-wire);font-size:10px}
.sch .bl{fill:var(--sch-bus);font-size:10px}
.sch .note{font-size:11.5px;white-space:pre}
.sch .pwr path{fill:none;stroke:var(--sch-sym);stroke-width:1.6}
.sch .pwn{fill:var(--sch-sym);font-size:11px;font-weight:700}.sch .pwv{fill:var(--sch-dim)}
.sch .tt{font-size:14px;font-weight:700}.sch .tbt{font-size:11px}
.sch [data-net]{transition:stroke .15s,fill .15s}
.sch .hl,.sch .hl polygon{stroke:var(--sch-hl)!important;stroke-width:3!important}
.sch g.hl text,.sch text.hl{fill:var(--sch-hl)!important}
.sch-bar{display:flex;flex-wrap:wrap;gap:8px 16px;align-items:center;font-size:var(--fs-1);color:var(--ink2)}
.sch-bar button{font:600 var(--fs-1) var(--sans);color:var(--ink);background:var(--surface);border:1px solid var(--line);border-radius:999px;min-height:34px;padding:0 14px;cursor:pointer}
.sch-bar output{font-family:var(--mono);color:var(--ink)}
.sch-text{margin-top:var(--sp-2)}
"""

JS = r"""
(()=>{
// schematic sheets: tabs, actual size, hover or tap a net to light every wire, pin and label on it; wires draw in once per sheet
const figs=[...document.querySelectorAll('.sch-fig')];if(!figs.length)return;
const out=document.getElementById('sch-net'),zb=document.getElementById('sch-zoom');
const tabs=[...document.querySelectorAll('.sch-tabs [role=tab]')],sheets=[...document.querySelectorAll('.sch-sheet')];
const shown=()=>sheets.find(x=>!x.hidden)||sheets[0];
function show(i,focus){tabs.forEach((t,k)=>{t.setAttribute('aria-selected',k===i);t.tabIndex=k===i?0:-1});
  sheets.forEach((x,k)=>x.hidden=k!==i);if(focus)tabs[i].focus();if(zb)sync();draw(sheets[i].querySelector('svg.sch'))}
tabs.forEach((t,k)=>{t.onclick=()=>show(k);t.onkeydown=e=>{if(e.key==='ArrowRight'||e.key==='ArrowLeft'){show((k+(e.key==='ArrowRight'?1:tabs.length-1))%tabs.length,true);e.preventDefault()}}});
function sync(){const z=shown().querySelector('.sch-fig').classList.contains('zoom');zb.setAttribute('aria-pressed',z);zb.textContent=z?'Fit to width':'Actual size'}
if(zb)zb.onclick=()=>{shown().querySelector('.sch-fig').classList.toggle('zoom');sync()};
let cur=null,curSvg=null;
function lit(svg,net){if(net===cur&&svg===curSvg)return;if(curSvg)curSvg.querySelectorAll('.hl').forEach(e=>e.classList.remove('hl'));cur=net;curSvg=svg;
  if(!net){if(out)out.textContent='none';return}
  const all=svg.querySelectorAll('[data-net="'+CSS.escape(net)+'"]');all.forEach(e=>e.classList.add('hl'));
  if(out)out.textContent=net+' · '+all.length+' items'}
const A=window.anime,RM=matchMedia('(prefers-reduced-motion: reduce)').matches,drawn=new Set();
function draw(svg){if(!svg||drawn.has(svg)||!A||RM)return;if(!svg.getBoundingClientRect().height)return;drawn.add(svg);
  A.animate(svg.querySelectorAll('.sym rect,.hsheet rect,.sym-g'),{opacity:[0,1],duration:500,ease:'outQuad',delay:A.stagger(40)});
  A.animate(A.svg.createDrawable(svg.querySelectorAll('.sw,.sb,.pp,.pb')),{draw:['0 0','0 1'],duration:700,ease:'inOutQuad',delay:A.stagger(5,{start:300})});
  A.animate(svg.querySelectorAll('.gl'),{opacity:[0,1],duration:400,delay:A.stagger(4,{start:600})})}
figs.forEach(f=>{const svg=f.querySelector('svg.sch');
  svg.addEventListener('pointerover',e=>{const t=e.target.closest('[data-net]');lit(svg,t?t.dataset.net:null)});
  svg.addEventListener('pointerleave',()=>lit(svg,null));
  svg.addEventListener('click',e=>{const g=e.target.closest('[data-goto]');if(g)show(+g.dataset.goto-1,true)});
  const io=new IntersectionObserver(es=>{if(es.some(x=>x.isIntersecting))draw(svg)},{threshold:.15});io.observe(svg)});
})();
"""


def section():
    import atlas_schematic_sys as S2
    return ('<h3>The chip, as a schematic</h3>'
            '<p>The OpenFrame chip drawn as KiCad sheets. Sheet 1 is the top level: the padframe, reset and straps, the pad '
            'multiplexer, the I2C target and pad control. Sheet 2 opens the system tile: the host interface, the version-2 front end, '
            'the scheduler, the crossbar, secure boot and the six engine slots. Every block has its reference designator, every pin its '
            'RTL port name, and every connection is a named net. Hover or tap any wire, pin or label to light the whole net; select the '
            'u_sys sheet on sheet 1 to open sheet 2. <b>Evidence: RTL.</b> The pad plan, the instances and the generate branches are read '
            'from the Verilog each time this page is built, so the sheets cannot drift from the design. Dashed symbols are branches the '
            'chip does not build. It is not a board schematic, and the whole chip has never been hardened.</p>'
            '<p class="sch-bar"><button type="button" id="sch-zoom" aria-pressed="false">Actual size</button>Lit net: <output id="sch-net">none</output></p>'
            '<div class="sch-tabs" role="tablist" aria-label="Schematic sheets">'
            '<button type="button" role="tab" id="sch-tab1" aria-controls="sch-s1" aria-selected="true">1 · Top level</button>'
            '<button type="button" role="tab" id="sch-tab2" aria-controls="sch-s2" aria-selected="false" tabindex="-1">2 · System tile</button></div>'
            f'<div class="sch-sheet" id="sch-s1" role="tabpanel" aria-labelledby="sch-tab1"><figure class="sch-fig" tabindex="0" aria-label="Sheet 1; scroll to pan on a narrow screen">{site_svg()}</figure>'
            + netlist_table() + '</div>'
            f'<div class="sch-sheet" id="sch-s2" role="tabpanel" aria-labelledby="sch-tab2" hidden><figure class="sch-fig" tabindex="0" aria-label="Sheet 2; scroll to pan on a narrow screen">{S2.site_svg()}</figure>'
            + S2.text_version() + '</div>')


if __name__ == "__main__":
    out = ROOT / "build/schematic.svg"
    out.parent.mkdir(exist_ok=True)
    out.write_text(site_svg().replace('<svg class="sch"', '<svg xmlns="http://www.w3.org/2000/svg" class="sch"'))
    print(out)
