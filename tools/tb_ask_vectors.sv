/*
 * tb_ask_vectors.sv -- prints what the scheduler's own cost RTL computes, for tools/ask_vectors.py
 *
 * Copyright (c) 2026 Aleksander J. Norman
 * SPDX-License-Identifier: Apache-2.0
 *
 * Six lanes of mom_cost_engine fed by mom_features and compared by mom_select,
 * wired as mom_top wires its parallel build (`make cost-mux` shows the shared
 * build decides the same). It checks nothing itself: the numbers it prints are
 * the reference the page's calculator is compared against.
 */
`default_nettype none
module tb_ask_vectors;
  import mom_pkg::*;
  localparam int N = 6;

  logic clk = 1'b0, rst_n = 1'b0;
  always #5 clk = ~clk;

  logic [127:0] wd_bits;
  logic [42:0]  row [N];
  logic [7:0]   k [N], q [N];
  logic [5:0]   elig;
  logic [11:0]  glob;                        // {bw_dma_log2, eps_mem, e_shift}
  logic         in_valid = 1'b0;

  wire                 in_ready, f_valid;
  work_desc_t          f_wd;
  wire [7:0]           lg_w, lg_q;
  wire signed [8:0]    lg_i;
  mom_features u_feat (.clk(clk), .rst_n(rst_n), .in_valid(in_valid), .in_ready(in_ready),
    .in_wd(work_desc_t'(wd_bits)), .out_valid(f_valid), .out_ready(1'b1), .out_wd(f_wd),
    .out_log2_w(lg_w), .out_log2_q(lg_q), .out_log2_i(lg_i));

  wire [N-1:0][COST_W-1:0] cost, tpred;
  wire [N-1:0] valid, capable;
  for (genvar e = 0; e < N; e++) begin : g_lane
    mom_cost_engine u_ce (.clk(clk), .rst_n(rst_n), .adv(1'b1),
      .log2_w(lg_w), .bytes_q(f_wd.bytes), .log2_i(lg_i), .dtype(f_wd.dtype), .op_class(f_wd.op_class),
      .lat_hint(f_wd.lat_hint), .lambda_sh(lambda_sh_of(f_wd.pwr_hint)), .param(eng_param_t'(row[e])),
      .k_cal(k[e]), .queue_depth(q[e]), .engine_busy_full(1'b0),
      .bw_dma_log2(glob[11:8]), .eps_mem(glob[7:4]), .e_shift(glob[3:0]),
      .cost(cost[e]), .t_pred(tpred[e]), .valid(valid[e]), .capable(capable[e]));
  end

  wire [2:0] sel; wire [COST_W-1:0] sel_cost, margin; wire any_valid, any_capable;
  mom_select #(.NENG(N)) u_sel (.cost(cost), .valid(capable & elig), .capable(capable & elig),
    .sel_engine(sel), .sel_cost(sel_cost), .any_valid(any_valid), .any_capable(any_capable), .sel_margin(margin));

  int fd, got, n = 0;
  reg [127:0] s0, s1, s2;                    // Icarus scans into plain registers only
  string path;
  initial begin
    if (!$value$plusargs("vec=%s", path)) $fatal(1, "no +vec=");
    fd = $fopen(path, "r");
    if (fd == 0) $fatal(1, "cannot open the vectors");
    repeat (3) @(negedge clk);
    rst_n = 1'b1;
    got = $fscanf(fd, "%h %h %h", s0, s1, s2);
    while (got == 3) begin
      wd_bits = s0; elig = s1[5:0]; glob = s2[11:0];
      for (int e = 0; e < N; e++) begin
        got = $fscanf(fd, "%h %h %h", s0, s1, s2);
        row[e] = s0[42:0]; k[e] = s1[7:0]; q[e] = s2[7:0];
        if (got != 3) $fatal(1, "short vector line");
      end
      @(negedge clk) in_valid = 1'b1;
      @(negedge clk) in_valid = 1'b0;        // the features are registered here
      @(negedge clk);                        // and the costs here
      $write("V %0d %0d %0d %0d %0d", lg_w, lg_i, any_capable, sel, margin);
      for (int e = 0; e < N; e++) $write(" %0d %0d %0d", capable[e], tpred[e], cost[e]);
      $write("\n");
      n = n + 1;
      got = $fscanf(fd, "%h %h %h", s0, s1, s2);
    end
    $display("END %0d", n);
    $finish;
  end
  wire _unused = &{1'b0, in_ready, f_valid, lg_q, sel_cost, any_valid, valid};
endmodule
`default_nettype wire
