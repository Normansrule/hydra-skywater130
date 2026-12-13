#!/usr/bin/env python3
"""uart_rx_model.py -- what tb_hydra_engine_cpu_rx must see (v73)

    python3 sys/tb/uart_rx_model.py <out dir>

Independent of the RTL: written from the register map in
sys/rtl/hydra_engine_cpu.sv's header and the programs' contract in
tools/cpu_rx_prog.mjs. Writes, as hex bytes one per line:
  pre.hex     sent before any job: after a frame with a bad stop bit and a
              one-clock glitch, these bytes arrive with no program popping
  a_rx.hex    sent to the polling program (ends with EOT)
  a_tx.hex    what it must print: the 4 bytes the queue kept from pre.hex,
              then a_rx, each letter's case swapped, EOT not printed
  b_rx.hex    sent back to back to the interrupt-driven program
  b_tx.hex    what it must print
and info.txt: "<pre count> <a_rx count> <b_rx count> <UART_RX word hex>
<poll a0> <irq a0>".
"""
import pathlib
import sys

RX_FIFO = 4
EOT = 0x04

def swap(b):
    return b ^ 0x20 if (0x41 <= b <= 0x5A or 0x61 <= b <= 0x7A) else b

def main():
    out = pathlib.Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    pre = list(b"aBcDeF")
    a_rx = list(b"Hello, HYDRA-130! 0123 xyz ~") + [EOT]
    b_rx = list(b"Interrupts: the quick brown FOX jumps over 13 lazy dogs.") + [EOT]

    kept, lost = pre[:RX_FIFO], len(pre) - RX_FIFO
    bad = 1                                 # the frame with a bad stop bit
    # UART_RX: [7:0] oldest byte, [8] waiting, [9] full, [23:16] lost, [31:24] bad stop
    word = kept[0] | 1 << 8 | (1 if len(kept) == RX_FIFO else 0) << 9 | lost << 16 | bad << 24

    a_tx = [swap(b) for b in kept + a_rx[:-1]]
    b_tx = [swap(b) for b in b_rx[:-1]]
    for name, data in (("pre", pre), ("a_rx", a_rx), ("a_tx", a_tx), ("b_rx", b_rx), ("b_tx", b_tx)):
        (out / f"{name}.hex").write_text("".join(f"{b:02x}\n" for b in data))
    (out / "info.txt").write_text(f"{len(pre)} {len(a_rx)} {len(b_rx)} {word:x} {len(a_tx)} {len(b_tx)}\n")

if __name__ == "__main__":
    main()
