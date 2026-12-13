#!/usr/bin/env python3
"""spi_model.py -- what tb_hydra_engine_cpu_spi must see (v73)

    python3 sys/tb/spi_model.py <out dir>

Independent of the RTL: from the program's contract in tools/cpu_spi_prog.mjs.
Writes, one hex byte per line:
  resp.hex   what the testbench's SPI target answers, byte by byte
  mosi.hex   what the target must receive: (5 + 37 i) mod 256
and info.txt: "<bytes> <a0 hex> <a1 hex> <first half period> <last half period>".
"""
import pathlib
import random
import sys

def main():
    out = pathlib.Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(130)                    # fixed: the same vectors every run
    n = 16
    resp = [rng.randrange(256) for _ in range(n)]
    resp[3], resp[11] = 0x00, 0xFF              # all-zero and all-one bytes
    mosi = [(5 + 37 * i) % 256 for i in range(n)]
    a0, a1 = sum(resp), 0
    for b in resp:
        a1 = (a1 * 31 + b) % (1 << 64)
    (out / "resp.hex").write_text("".join(f"{b:02x}\n" for b in resp))
    (out / "mosi.hex").write_text("".join(f"{b:02x}\n" for b in mosi))
    (out / "info.txt").write_text(f"{n} {a0:x} {a1:x} 3 6\n")

if __name__ == "__main__":
    main()
