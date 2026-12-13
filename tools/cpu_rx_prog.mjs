#!/usr/bin/env node
/*
 * cpu_rx_prog.mjs -- two Sixfold programs for the CPU's console receiver (v73)
 *
 *   node tools/cpu_rx_prog.mjs <sixfold checkout> <out dir>
 *
 * Writes <out>/poll/prog.hex and <out>/irq/prog.hex, assembled by Sixfold's
 * own assembler (model/asm.js). Both read bytes from UART_RX (0x1000_0090),
 * swap the case of ASCII letters, print the result through PUTCHAR and stop
 * at EOT (0x04), which they do not print. On halt (TOHOST 1):
 *   a0  bytes printed
 *   a1  interrupts taken (irq) or 0 (poll)
 *   a2  UART_RX as the program first read it (poll) or 0 (irq)
 * poll  waits on UART_RX[8] and pops with a store.
 * irq   enables the receive interrupt (IRQ_ENABLE[0], mie.MEIE, mstatus.MIE);
 *       its handler checks mcause (machine external interrupt, else TOHOST
 *       3), pops every waiting byte into a 256-byte ring and returns; the
 *       main loop prints from the ring.
 * Sixfold's model has no receiver, so tb_hydra_engine_cpu_rx checks these
 * programs against sys/tb/uart_rx_model.py instead.
 */
import fs from 'node:fs';
import path from 'node:path';
import url from 'node:url';

const [root, out] = process.argv.slice(2);
if (!root || !out) { console.error('usage: cpu_rx_prog.mjs <sixfold checkout> <out dir>'); process.exit(2); }
const asm = await import(url.pathToFileURL(path.resolve(root, 'model/asm.js')));

// swap the case of t0 when it is an ASCII letter, then print it (waits while
// the transmit queue is full); uses t2..t4
const swapPrint = (tag) => `
    ori  t2, t0, 0x20
    addi t2, t2, -97
    li   t3, 26
    bgeu t2, t3, put_${tag}
    xori t0, t0, 0x20
put_${tag}:
    ld   t4, 0x88(s0)           # UART_STATUS
    andi t4, t4, 2              # queue full
    bnez t4, put_${tag}
    sb   t0, 0(s0)              # PUTCHAR
    addi a0, a0, 1
`;

const poll = `
    .equ DEV, 0x10000000
    li   s0, DEV
    li   a0, 0
    li   a1, 0
    ld   a2, 0x90(s0)           # UART_RX before any pop
loop:
    ld   t0, 0x90(s0)
    andi t1, t0, 0x100          # a byte waits
    beqz t1, loop
    andi t0, t0, 0xff
    sd   zero, 0x90(s0)         # pop it
    li   t1, 4
    beq  t0, t1, done
${swapPrint('p')}
    j    loop
done:
    halt
`;

const irq = `
    .equ DEV, 0x10000000
    li   s0, DEV
    la   t0, handler
    csrw mtvec, t0
    la   s1, ring
    li   s2, 0                  # ring: the handler's write index
    li   s3, 0                  # ring: the main loop's read index
    li   s4, 0                  # interrupts taken
    li   a0, 0
    li   a2, 0
    li   t0, 1
    sd   t0, 0x98(s0)           # IRQ_ENABLE: receive
    li   t0, 0x800
    csrs mie, t0                # mie.MEIE
    csrsi mstatus, 8            # mstatus.MIE
main:
    beq  s3, s2, main
    add  t1, s1, s3
    lbu  t0, 0(t1)
    addi s3, s3, 1
    andi s3, s3, 255
    li   t1, 4
    beq  t0, t1, done
${swapPrint('i')}
    j    main
done:
    csrci mstatus, 8
    mv   a1, s4
    halt
handler:
    csrr t5, mcause
    li   t6, -1
    slli t6, t6, 63
    addi t6, t6, 11             # machine external interrupt
    bne  t5, t6, badcause
hloop:
    ld   t5, 0x90(s0)
    andi t6, t5, 0x100
    beqz t6, hret
    sd   zero, 0x90(s0)
    add  t6, s1, s2
    sb   t5, 0(t6)
    addi s2, s2, 1
    andi s2, s2, 255
    j    hloop
hret:
    addi s4, s4, 1
    mret
badcause:
    csrwi tohost, 3
    j    badcause
    .align 3
ring:
    .zero 256
`;

for (const [name, src] of [['poll', poll], ['irq', irq]]) {
  const img = asm.assemble(src);
  const d = path.join(out, name);
  fs.mkdirSync(d, { recursive: true });
  fs.writeFileSync(path.join(d, 'prog.hex'), asm.toHex(img));
}
console.log(`cpu_rx_prog: poll and irq, entry ${asm.RESET_PC.toString(16)}`);
