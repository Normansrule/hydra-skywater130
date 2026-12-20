"""Sheet 2 of the chip schematic: inside u_sys, the system tile the OpenFrame
chip's microcontroller build instantiates (sys/rtl/hydra_sys_tile.sv).

As on sheet 1, nothing is drawn from memory. Every instance on the sheet is
looked up in the source by module and instance name, and the parser fails if
one has gone. Which generate branch each slot takes is worked out from the
parameters of the instance in sky130/rtl/hydra_mcu_core.sv, using the same
rules the source states (its REAL_* localparams, which are checked to still
read the way this file assumes). A slot whose branch is not generated is drawn
dashed and says why.
"""
import hashlib
import re

import atlas_schematic as A

SRC = A.ROOT / "sys/rtl/hydra_sys_tile.sv"

# the rules this file relies on, as the source writes them
RULES = [
    "localparam bit REAL_TPU     = (TPU_ENGINE == TPU_PATTERN);",
    "localparam bit TPU_FROM_MEM = (TPU_ENGINE == TPU_MEMORY);",
    "localparam bit REAL_SIMD    = (SIMD_ENGINE == SIMD_PATTERN);",
    "localparam bit REAL_GPU     = (GPU_ENGINE == 1) && (NENG > 5);",
    "localparam bit REAL_CPU = (CPU_ENGINE == 1);",
    "localparam bit SBOOT = REAL_CPU && (SECURE_BOOT != 0);",
    "localparam int unsigned TPU_MODEL = 0, TPU_PATTERN = 1, TPU_MEMORY = 2;",
]


# engines the system tile gained later: parameter -> (key, rule, instance, module). The rule and the instance
# are required only when the chip sets the parameter, so the sheet is right before and after they exist.
LATER = {
    "NTT_ENGINE": ("REAL_NTT", "localparam bit REAL_NTT     = (NTT_ENGINE == 1);", "u_ntt", "hydra_engine_ntt_slot"),
    "CRYPTO_ENGINE": ("REAL_HASH", "localparam bit REAL_HASH    = (CRYPTO_ENGINE == 1);", "u_crypto", "hydra_engine_hash"),
}


def instances():
    src = SRC.read_text()
    pat = re.compile(r"\b(\w+)\s*(?:#\s*\((?:[^()]|\((?:[^()]|\([^()]*\))*\))*\))?\s*(u_\w+)\s*\(", re.S)
    return {u: m for m, u in pat.findall(src)}


def config():
    src = SRC.read_text()
    missing = [r for r in RULES if r not in src]
    if missing:
        raise SystemExit(f"atlas_schematic_sys: {SRC.name} no longer states {missing}; update tools/atlas_schematic_sys.py")
    P = A.sys_params()
    num = lambda k, d=0: int(re.sub(r"\D", "", P.get(k, str(d))) or d)
    neng = num("NENG", 5)
    c = {"NENG": neng, "REAL_CPU": num("CPU_ENGINE") == 1, "REAL_TPU": num("TPU_ENGINE") == 1,
         "TPU_FROM_MEM": num("TPU_ENGINE") == 2, "REAL_SIMD": num("SIMD_ENGINE") == 1,
         "REAL_GPU": num("GPU_ENGINE") == 1 and neng > 5, "ABI_V2": num("ABI_V2") != 0,
         "CPU_MEM_BYTES": num("CPU_MEM_BYTES"), "CPU_CACHE_SETS": num("CPU_CACHE_SETS"), "CPU_SRAM": num("CPU_SRAM") != 0}
    c["SBOOT"] = c["REAL_CPU"] and num("SECURE_BOOT") != 0
    inst = instances()
    for param, (key, rule, u, mod) in LATER.items():
        c[key] = num(param) == 1
        if c[key] and (rule not in src or inst.get(u) != mod):
            raise SystemExit(f"atlas_schematic_sys: the chip sets {param} but {SRC.name} does not state '{rule}' "
                             f"with {mod} {u}; update tools/atlas_schematic_sys.py")
    return c


def build():
    C = config()
    inst = instances()
    need = {"u_spi": "hydra_tt_spi", "u_regs": "hydra_tt_regs", "u_mom": "mom_top", "u_xbar": "mom_xbar",
            "u_abi": "hydra_abi_v2", "u_sboot": "hydra_secure_boot", "u_cpu": "hydra_engine_cpu",
            "u_simd": "hydra_engine_simd", "u_tpu": "hydra_engine_tpu", "u_memtpu": "hydra_engine_tpu_dma",
            "u_gpu": "hydra_engine_gpu"}
    bad = {u: m for u, m in need.items() if inst.get(u) != m}
    if bad:
        raise SystemExit(f"atlas_schematic_sys: instances not found as drawn in {SRC.name}: {bad}")
    S = A.Sheet()
    A.frame(S)
    neng = C["NENG"]

    # ---- sheet ports (hierarchical labels), left edge ---------------------
    S.text(60, 92, "Sheet ports (u_sys)", "ref")
    ports = [("UI_IN[2:0]", "SCK, COPI, CSn"), ("UI_IN[7:6]", "latency profile"), ("UO_OUT[7:0]", "CIPO, status"),
             ("UIO_OUT[7:0]", "engine busy"), ("MEM_WE", ""), ("MEM_BANK[1:0]", ""), ("MEM_ADDR[15:0]", ""),
             ("MEM_WDATA[31:0]", ""), ("MEM_RDATA[31:0]", ""), ("CPU_UART_TX", "to pad 29"),
             ("CPU_GPIO_OUT[15:0]", "LEDS"), ("GPIO_IN[43:29]", "BUTTONS")]
    for k, (net, d) in enumerate(ports):
        y = 120 + k * 30
        S.add(f'<path class="sw" data-net="{A.esc(net)}" d="M60 {y} L80 {y}"/>')
        S.glabel(80, y, net, "R")
        if d:
            S.text(60, y + 15, d, "dsc")

    # ---- column A: host interface -----------------------------------------
    XA, WA = 330, 170
    S.box(XA, 110, WA, 170, "U10", inst["u_spi"], ("u_spi: SPI target, mode 0,", "the tile's own byte framing"))
    S.pin(XA, 130, "L", "sck_i", "UI_IN[0]")
    S.pin(XA, 150, "L", "copi_i", "UI_IN[1]")
    S.pin(XA, 170, "L", "csn_i", "UI_IN[2]")
    S.pin(XA + WA, 130, "R", "cipo_o", "CIPO")
    S.pin(XA + WA, 160, "R", "rx_byte", "RX_BYTE[7:0]", bus=True)
    S.pin(XA + WA, 180, "R", "rx_valid", "RX_VALID")
    S.pin(XA + WA, 200, "R", "rx_index", "RX_INDEX[4:0]", bus=True)
    S.pin(XA + WA, 230, "R", "tx_byte", "TX_BYTE[7:0]", bus=True)
    S.pin(XA + WA, 250, "R", "tx_load", "TX_LOAD")

    S.box(XA, 360, WA, 330, "U11", inst["u_regs"], ("u_regs: the tile's register map,", "HOST_COMP 0: engines complete", "their own jobs"))
    for k, (nm, net) in enumerate((("rx_byte", "RX_BYTE[7:0]"), ("rx_valid", "RX_VALID"), ("rx_index", "RX_INDEX[4:0]"),
                                   ("tx_byte", "TX_BYTE[7:0]"), ("tx_load", "TX_LOAD"))):
        S.pin(XA, 380 + k * 22, "L", nm, net, bus="[" in net)
    for k, (nm, net) in enumerate((("disp_fire", "DISP_FIRE"), ("disp_engine", "DISP_ENGINE[2:0]"), ("disp_tag", "DISP_TAG[3:0]"))):
        S.pin(XA, 520 + k * 22, "L", nm, net, bus="[" in net)
    for k, (nm, net) in enumerate((("wd", "WD[127:0]"), ("wd_valid", "WD_VALID"), ("wd_ready", "WD_READY"),
                                   ("csr_*", "CSR"), ("fence_tag", "FENCE_TAG[3:0]"), ("disp_accept", "HOST_HOLD_N"),
                                   ("irq", "IRQ"), ("last_engine", "LAST_ENGINE[2:0]"))):
        S.pin(XA + WA, 380 + k * 28, "R", nm, net, bus="[" in net or net == "CSR")

    # ---- column B: front end, ABI v2, scheduler ---------------------------
    XB, WB = 820, 180
    S.box(XB, 110, WB, 160, "U12", "work source select", ("inline logic: the CPU's dispatch", "port goes first when both offer"))
    S.pin(XB, 130, "L", "host wd", "WD[127:0]", bus=True)
    S.pin(XB, 150, "L", "host valid", "WD_VALID")
    S.pin(XB, 180, "L", "cpu wd", "CPU_DISP_WD[127:0]", bus=True)
    S.pin(XB, 200, "L", "cpu hdr", "CPU_DISP_HDR[63:0]", bus=True)
    S.pin(XB, 220, "L", "cpu valid", "CPU_DISP_VALID")
    S.pin(XB + WB, 140, "R", "fe_body", "FE_BODY", bus=True)
    S.pin(XB + WB, 160, "R", "fe_hdr", "FE_HDR[63:0]", bus=True)
    S.pin(XB + WB, 180, "R", "fe_valid", "FE_VALID")
    S.pin(XB + WB, 210, "R", "fe_ready", "FE_READY")

    abi_kind = "ic" if C["ABI_V2"] else "ic gen-off"
    S.box(XB, 350, WB, 220, "U13", inst["u_abi"] if C["ABI_V2"] else "ABI v1 pass-through",
          ("u_abi: eligibility before cost;", "context handles; refusal codes",
           "healthy = slots ready, CPU booted") if C["ABI_V2"] else ("ABI_V2 = 0: no eligibility check",), abi_kind)
    S.pin(XB, 370, "L", "in_body", "FE_BODY", bus=True)
    S.pin(XB, 390, "L", "in_hdr", "FE_HDR[63:0]", bus=True)
    S.pin(XB, 410, "L", "in_valid", "FE_VALID")
    S.pin(XB, 450, "L", "healthy", f"HEALTHY[{neng-1}:0]", bus=True)
    S.pin(XB, 470, "L", "cpu ok", "CPU_BOOT_OK")
    S.pin(XB + WB, 370, "R", "out_body", "S_WD", bus=True)
    S.pin(XB + WB, 390, "R", "out_valid", "S_WD_VALID")
    S.pin(XB + WB, 410, "R", "out_elig", f"S_ELIG[{neng-1}:0]", bus=True)
    S.pin(XB + WB, 450, "R", "err_valid", "ABI_ERR")
    S.pin(XB + WB, 470, "R", "err_code", "ABI_CODE[3:0]", bus=True)
    S.pin(XB + WB, 500, "R", "in_ready", "FE_READY")

    S.box(XB, 650, WB, 260, "U14", inst["u_mom"], (f"u_mom: NENG {neng}, QMAX 4: features,", "cost engine, select, scoreboard,", "calibration"))
    S.pin(XB, 670, "L", "wd", "S_WD", bus=True)
    S.pin(XB, 690, "L", "wd_valid", "S_WD_VALID")
    S.pin(XB, 710, "L", "eng_elig", f"S_ELIG[{neng-1}:0]", bus=True)
    S.pin(XB, 750, "L", "comp_valid", "COMP_VALID")
    S.pin(XB, 770, "L", "comp_tag", "COMP_TAG[3:0]", bus=True)
    S.pin(XB, 810, "L", "csr_*", "CSR", bus=True)
    S.pin(XB, 830, "L", "fence_tag", "FENCE_TAG[3:0]", bus=True)
    S.pin(XB + WB, 670, "R", "disp_valid", "DISP_VALID")
    S.pin(XB + WB, 690, "R", "disp_accept", "DISP_ACCEPT")
    S.pin(XB + WB, 710, "R", "disp_engine", "DISP_ENGINE[2:0]", bus=True)
    S.pin(XB + WB, 730, "R", "disp_tag", "DISP_TAG[3:0]", bus=True)
    S.pin(XB + WB, 750, "R", "disp_wd", "DISP_WD", bus=True)
    S.pin(XB + WB, 790, "R", "err_unsupported", "M_ERR")
    S.pin(XB + WB, 830, "R", "obs_cal_updates", "CAL_UPDATES[15:0]", bus=True)

    # ---- column C: crossbar and secure boot -------------------------------
    XC, WC = 1320, 170
    BUSX = 1680
    S.box(XC, 110, WC, 300, "U15", inst["u_xbar"], ("u_xbar: routes dispatches out and", "completions back; proved"))
    for k, (nm, net) in enumerate((("disp_valid", "DISP_VALID"), ("disp_accept", "DISP_ACCEPT"), ("disp_engine", "DISP_ENGINE[2:0]"),
                                   ("disp_tag", "DISP_TAG[3:0]"), ("disp_wd", "DISP_WD"))):
        S.pin(XC, 130 + k * 22, "L", nm, net, bus="[" in net or net == "DISP_WD")
    S.pin(XC, 270, "L", "comp_valid", "COMP_VALID")
    S.pin(XC, 290, "L", "comp_tag", "COMP_TAG[3:0]", bus=True)
    for k, (nm, net) in enumerate((("eng_valid", f"ENG_VALID[{neng-1}:0]"), ("eng_ready", f"ENG_READY[{neng-1}:0]"),
                                   ("eng_wd", "ENG_WD"), ("eng_tag", f"ENG_TAG[{neng*4-1}:0]"), ("eng_done", f"ENG_DONE[{neng-1}:0]"),
                                   ("eng_done_tag", f"ENG_DONE_TAG[{neng*4-1}:0]"), ("eng_busy", f"ENG_BUSY[{neng-1}:0]"))):
        y = 130 + k * 28
        x2 = S.pin(XC + WC, y, "R", nm, net, bus=True, label=False)
        S.wire([(x2, y), (BUSX, y)], "ENG", bus=True)
        S.text(x2 + 6, y - 4, net, "bl")
    S.pin(XC + WC, 370, "R", "err_bad_engine", None, nc=False)
    S.text(XC + WC + 24, 374, "→ uo_out[1]", "tie")

    sb_kind = "ic" if C["SBOOT"] else "ic gen-off"
    S.box(XC, 500, WC, 210, "U16", inst["u_sboot"], ("u_sboot: SHA-256 of the CPU image", "against BOOT_GOLDEN; locks the", "loader and debug once verified")
          if C["SBOOT"] else ("not generated: SECURE_BOOT = 0",), sb_kind)
    S.pin(XC, 520, "L", "boot_start", "CTL_WRITE")
    S.pin(XC, 540, "L", "boot_len", "SB_LEN", bus=True)
    S.pin(XC, 560, "L", "rd_data", "CPU_RDATA[31:0]", bus=True)
    S.pin(XC + WC, 520, "R", "verified", "CPU_BOOT_OK")
    S.pin(XC + WC, 540, "R", "lock_load", "SB_LOCK_LOAD")
    S.pin(XC + WC, 560, "R", "lock_debug", "SB_LOCK_DEBUG")
    S.pin(XC + WC, 590, "R", "rd_addr", "SB_RD_ADDR", bus=True)
    S.pin(XC + WC, 620, "R", "digest, pcr", "SB_DIGEST[255:0]", bus=True)

    # ---- column D: the engine slots ---------------------------------------
    XD, WD = 1720, 170
    slots = [
        (0, "U20", "u_cpu", C["REAL_CPU"], (f"Sixfold RV64; {C['CPU_MEM_BYTES'] // 1024} KiB on {C['CPU_MEM_BYTES'] // 2048} SRAM macros" if C["CPU_SRAM"] else "Sixfold RV64",
                                            f"{C['CPU_CACHE_SETS']}-set caches; UART, GPIO, SPI, PWM")),
        (1, "U21", "u_simd", C["REAL_SIMD"], ("4 lanes × 32-bit vector unit",)),
        (2, "U22", "u_memtpu" if C["TPU_FROM_MEM"] else "u_tpu", C["REAL_TPU"] or C["TPU_FROM_MEM"], ("4×4 INT8 systolic array",)),
        (3, "U23", "u_ntt", True, ("NTT butterflies; INT8 GEMM on them",)) if C["REAL_NTT"] else
        (3, "U23", None, False, ("butterflies: latency model g_eng[3]",)),
        (4, "U24", "u_crypto", True, ("SHA-256 over a 512-word bank; no cipher",)) if C["REAL_HASH"] else
        (4, "U24", None, False, ("crypto: latency model g_eng[4]",)),
        (5, "U25", "u_gpu", C["REAL_GPU"], ("Pixelstorm SIMT GPU",)),
    ]
    for k, (e, ref, u, real, d) in enumerate(slots):
        y = 100 + k * 165
        exists = e < neng
        if u and real:
            val, kind, desc = inst[u], "ic", d
        elif not exists:
            val, kind, desc = "slot absent", "ic gen-off", (f"NENG = {neng}: no slot {e}.", "Planned for the chip")
        elif u:
            val, kind, desc = "latency model", "ic gen-off", (f"{inst[u]} not generated;", f"g_eng[{e}] counts LAT_FAST + 7·{e}")
        else:
            val, kind, desc = "latency model", "ic gen-off", d
        S.box(XD, y, WD, 100, f"{ref} · slot {e}", val, desc, kind)
        if exists:
            for yy, nm, net, b in ((y + 20, "eng_valid", f"ENG_VALID[{e}]", False), (y + 40, "eng_wd", "ENG_WD", True),
                                   (y + 60, "eng_tag", f"ENG_TAG[{e*4+3}:{e*4}]", True)):
                x2 = S.pin(XD, yy, "L", nm, net, bus=b, label=False)
                S.add(f'<path class="be" data-net="ENG" d="M{x2} {yy} L{BUSX + 10} {yy} L{BUSX} {yy - 10}"/>')
            last_bus_y = y + 60
            S.pin(XD + WD, y + 20, "R", "eng_done", f"ENG_DONE[{e}]")
            S.pin(XD + WD, y + 40, "R", "eng_ready", f"ENG_READY[{e}]")
        if e == 0 and real:
            S.pin(XD + WD, y + 70, "R", "uart_tx", "CPU_UART_TX")
            S.pin(XD + WD, y + 90, "R", "disp_*", "CPU_DISP_WD[127:0]", bus=True)

    S.wire([(BUSX, 120), (BUSX, last_bus_y)], "ENG", bus=True)
    S.add(f'<g class="gl" data-net="ENG"><text x="{BUSX - 6}" y="{last_bus_y + 18}" text-anchor="end" class="bl">ENG{{VALID WD TAG}} bus</text></g>')

    # ---- notes and title ---------------------------------------------------
    notes = ["1. The host and the CPU share one front end (U12). A job keeps its source until the scheduler dispatches or refuses it.",
             "2. U13 checks eligibility before U14 compares costs: an engine that cannot run a job is never costed, never a fallback.",
             "3. The CPU slot is eligible only after U16 verifies its image; the loader and debug reads then lock.",
             "4. UI_IN[7:6] picks a live latency profile for the model slots, so bring-up can watch calibration move both ways.",
             "5. CTRL.HOLD in U11 stalls every engine's ready: the honest equivalent of the tile's back-pressure.",
             "6. Dashed symbols are generate branches the chip's parameters do not build; each says why."]
    for k, n in enumerate(notes):
        S.text(330, 1000 + k * 17, n, "note")
    A.title_block(S, "HYDRA-130 · system tile (u_sys)", "Title: hydra_sys_tile, MCU build parameters",
                  hashlib.sha256(SRC.read_bytes()).hexdigest()[:12], "2/2")
    return S


def site_svg():
    S = build()
    return (f'<svg class="sch" viewBox="0 0 {A.W} {A.H}" role="img" aria-labelledby="sch2-t sch2-d">'
            '<title id="sch2-t">Schematic sheet 2: inside the system tile</title>'
            '<desc id="sch2-d">The SPI target U10 and register map U11, the work source select U12, the version-2 front end U13, '
            'the scheduler U14, the crossbar U15, secure boot U16 and the six engine slots U20 to U25, joined by named nets. '
            'The text version below lists each block and what drives it.</desc>' + "".join(S.o) + "</svg>")


def text_version():
    C = config()
    inst = instances()
    rows = [("U10", inst["u_spi"], "SPI target on UI_IN[2:0]; bytes to and from the register map"),
            ("U11", inst["u_regs"], "register map; presents the host's descriptor (WD) and observes each dispatch"),
            ("U12", "inline logic", "chooses the CPU's dispatch port first, else the host's descriptor"),
            ("U13", inst["u_abi"] if C["ABI_V2"] else "pass-through", "ABI v2: eligibility, contexts, refusal codes" if C["ABI_V2"] else "ABI v1: no checks"),
            ("U14", inst["u_mom"], f"the scheduler over {C['NENG']} slots"),
            ("U15", inst["u_xbar"], "dispatch out, completions back"),
            ("U16", inst["u_sboot"] if C["SBOOT"] else "not generated", "verifies the CPU image before the CPU slot is eligible")]
    for e, real, u in ((0, C["REAL_CPU"], "u_cpu"), (1, C["REAL_SIMD"], "u_simd"), (2, C["REAL_TPU"] or C["TPU_FROM_MEM"], "u_memtpu" if C["TPU_FROM_MEM"] else "u_tpu"),
                       (3, C["REAL_NTT"], "u_ntt"), (4, C["REAL_HASH"], "u_crypto"), (5, C["REAL_GPU"], "u_gpu")):
        what = inst[u] if (u and real) else ("absent (NENG = %d)" % C["NENG"] if e >= C["NENG"] else "latency model")
        rows.append((f"U2{e}", what, f"engine slot {e}"))
    body = "".join(f"<tr><td>{a}</td><td><code>{A.esc(b)}</code></td><td>{A.esc(c)}</td></tr>" for a, b, c in rows)
    return ('<details class="sch-text"><summary>Text version: sheet 2</summary><table class="rv-t"><thead><tr><th>Ref</th>'
            f'<th>Module</th><th>Role</th></tr></thead><tbody>{body}</tbody></table></details>')
