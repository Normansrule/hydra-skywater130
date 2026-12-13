#!/usr/bin/env node
/*
 * cpu_pwm_prog.mjs -- a Sixfold program for the CPU's two PWM channels (v73)
 *
 *   node tools/cpu_pwm_prog.mjs <sixfold checkout> <out dir> <period> <d0> <d1> <d0b> <d1b>
 *
 * Writes <out>/prog.hex (Sixfold's own assembler). The program sets the
 * period and duties d0, d1, turns both channels on, waits, writes duties
 * d0b, d1b while they run, waits again, turns them off and halts (TOHOST 1).
 * The values come from sys/tb/pwm_model.py; tb_hydra_engine_cpu_pwm checks the
 * pins against it.
 */
import fs from 'node:fs';
import path from 'node:path';
import url from 'node:url';

const [root, out, ...v] = process.argv.slice(2);
if (!root || !out || v.length !== 5) { console.error('usage: cpu_pwm_prog.mjs <sixfold> <out> <period> <d0> <d1> <d0b> <d1b>'); process.exit(2); }
const [per, d0, d1, d0b, d1b] = v.map(Number);
const asm = await import(url.pathToFileURL(path.resolve(root, 'model/asm.js')));
const hex = (x) => '0x' + x.toString(16);

const src = `
    .equ DEV, 0x10000000
    li   s0, DEV
    li   t0, ${per}
    sd   t0, 0xB8(s0)           # PWM_PERIOD
    li   t0, ${hex(d1 * 65536 + d0)}
    sd   t0, 0xC0(s0)           # PWM_DUTY
    li   t0, 3
    sd   t0, 0xB0(s0)           # PWM_CTRL: both channels on
    li   t1, 300
wait1:
    addi t1, t1, -1
    bnez t1, wait1
    li   t0, ${hex(d1b * 65536 + d0b)}
    sd   t0, 0xC0(s0)           # new duties, taken at the next wrap
    li   t1, 300
wait2:
    addi t1, t1, -1
    bnez t1, wait2
    sd   zero, 0xB0(s0)         # off: the LEDS bits again
    halt
`;
const img = asm.assemble(src);
fs.mkdirSync(out, { recursive: true });
fs.writeFileSync(path.join(out, 'prog.hex'), asm.toHex(img));
console.log('cpu_pwm_prog: written');
