#!/usr/bin/env python3
"""pwm_model.py -- what tb_hydra_engine_cpu_pwm must see on the PWM pins (v73)

    python3 sys/tb/pwm_model.py <out dir>      prints "<period> <d0> <d1> <d0b> <d1b>"

Independent of the RTL: from the register description in
sys/rtl/hydra_engine_cpu.sv. A channel with duty d over period p is high for
min(d, p) clocks of every period, starting at count 0, and a duty written
while it runs takes effect at the next wrap. Writes <out>/runs.txt, per
channel and phase: the high and low run lengths of one period ("<ch>
<phase> <high> <low>"), where low 0 means always high and high 0 always low.
"""
import pathlib
import sys

PERIOD, D0, D1, D0B, D1B = 10, 3, 7, 10, 0     # second phase: always high, always low

def runs(d, p):
    h = min(d, p)
    return h, p - h

def main():
    out = pathlib.Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    lines = []
    for ch, (a, b) in enumerate(((D0, D0B), (D1, D1B))):
        for ph, d in ((1, a), (2, b)):
            h, l = runs(d, PERIOD)
            lines.append(f"{ch} {ph} {h} {l}")
    (out / "runs.txt").write_text("\n".join(lines) + "\n")
    print(PERIOD, D0, D1, D0B, D1B)

if __name__ == "__main__":
    main()
