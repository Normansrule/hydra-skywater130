# =============================================================================
# hydra_xcompute.s: HYDRA's own short check of Sixfold's packed instructions on the CPU slot (v71)
#
# Two packed instructions on byte lanes chosen for their edge cases: lanes that overflow (0x80 + 0x80,
# 0xFF + 0x01, 0x7F + 0x81 must stop at 0xFF in paddus.b and round to 0x80 in pavgu.b), a lane of 0,
# and small lanes. The expected words are worked out by hand, byte by byte (below), not by Sixfold's
# model, so make cpu-xcompute checks the model against them before comparing the RTL with the model.
#
#   t0 bytes      80 FF 7F 00 01 02 03 04
#   t1 bytes      80 01 81 01 02 03 04 05
#   paddus.b      FF FF FF 01 03 05 07 09    min(a + b, 255)
#   pavgu.b       80 80 80 01 02 03 04 05    (a + b + 1) / 2
#
# a1 = paddus.b result, a2 = pavgu.b result, a0 = 0 when both equal the hand values.
# EXPECT: a0 = 0
# EXPECT: a1 = 0xFFFFFF0103050709
# EXPECT: a2 = 0x8080800102030405
# =============================================================================
    li   t0, 0x80FF7F0001020304
    li   t1, 0x8001810102030405
    paddus.b a1, t0, t1
    pavgu.b  a2, t0, t1
    nop                              # a packed result is ready two cycles later (computed in MEMORY)
    nop
    li   t2, 0xFFFFFF0103050709
    li   t3, 0x8080800102030405
    xor  t4, a1, t2
    xor  t5, a2, t3
    or   a0, t4, t5
    halt
