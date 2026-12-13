#!/usr/bin/env node
/*
 * cpu_spi_prog.mjs -- a Sixfold program for the CPU's SPI controller (v73)
 *
 *   node tools/cpu_spi_prog.mjs <sixfold checkout> <out dir>
 *
 * Writes <out>/prog.hex, assembled by Sixfold's own assembler. The program
 * enables the controller with CS high at 3 clocks per half period, selects
 * the target (CS low), sends 16 bytes, byte i = (5 + 37 i) mod 256, and
 * switches to 6 clocks per half period from byte 8 on. After each byte it
 * reads what came back. Then it deselects (CS high), disables the
 * controller and halts (TOHOST 1) with
 *   a0  the sum of the 16 received bytes
 *   a1  h = h * 31 + byte over them, from h = 0 (64 bits)
 * Sixfold's model has no SPI controller; tb_hydra_engine_cpu_spi checks this
 * against sys/tb/spi_model.py.
 */
import fs from 'node:fs';
import path from 'node:path';
import url from 'node:url';

const [root, out] = process.argv.slice(2);
if (!root || !out) { console.error('usage: cpu_spi_prog.mjs <sixfold checkout> <out dir>'); process.exit(2); }
const asm = await import(url.pathToFileURL(path.resolve(root, 'model/asm.js')));

const src = `
    .equ DEV, 0x10000000
    li   s0, DEV
    li   t0, 0x0303             # SPI_CTRL: 3 clocks per half period, CS high, enabled
    sd   t0, 0xA0(s0)
    li   t0, 0x0301             # CS low: select the target
    sd   t0, 0xA0(s0)
    li   s1, 0                  # i
    li   s2, 5                  # the byte to send
    li   a0, 0
    li   a1, 0
    li   t3, 31
loop:
    li   t1, 8
    bne  s1, t1, send
    li   t0, 0x0601             # from byte 8: 6 clocks per half period
    sd   t0, 0xA0(s0)
send:
    andi t0, s2, 0xff
    sd   t0, 0xA8(s0)           # SPI_DATA: send it
busy:
    ld   t1, 0xA8(s0)
    andi t2, t1, 0x100
    bnez t2, busy
    andi t1, t1, 0xff
    add  a0, a0, t1
    mul  a1, a1, t3
    add  a1, a1, t1
    addi s1, s1, 1
    addi s2, s2, 37
    li   t1, 16
    blt  s1, t1, loop
    li   t0, 0x0603             # CS high
    sd   t0, 0xA0(s0)
    sd   zero, 0xA0(s0)         # disabled: the LEDS bits again
    halt
`;
const img = asm.assemble(src);
fs.mkdirSync(out, { recursive: true });
fs.writeFileSync(path.join(out, 'prog.hex'), asm.toHex(img));
console.log('cpu_spi_prog: written');
