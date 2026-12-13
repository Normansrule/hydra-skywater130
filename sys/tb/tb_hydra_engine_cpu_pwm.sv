// =============================================================================
// tb_hydra_engine_cpu_pwm.sv -- the CPU's two PWM channels (v73)
// =============================================================================
// The program (tools/cpu_pwm_prog.mjs) turns both channels on, changes their
// duties while they run, then turns them off. Every clock the channels are on,
// their pins (GPIO 6 and 7: gpio_out[5], [6]) are cut here into runs of equal
// level. Against sys/tb/pwm_model.py's runs.txt: before the change every run
// is one period's high or low run exactly, starting high; the change comes at
// a wrap (no run cut short) and the last run is the second phase's level for
// at least a period; the other pins stay the LEDS register throughout.
//
//   +dir=<dir>   prog.hex, runs.txt
// =============================================================================
`timescale 1ns/1ps
`default_nettype none
module tb_hydra_engine_cpu_pwm;
  parameter bit CACHED = 1'b0;
  logic clk = 0, rst_n = 0;
  always #5 clk = ~clk;

  logic         eng_valid = 0;
  wire          eng_ready;
  logic [3:0]   eng_tag = 0;
  wire          eng_done;
  wire  [3:0]   eng_done_tag;
  wire  [1:0]   job_status;
  wire  [63:0]  tohost;
  logic         ld_we = 0, cfg_we = 0, cfg_addr = 0;
  logic [13:0]  ld_addr = 0;
  logic [31:0]  ld_data = 0, cfg_data = 0;
  wire          ld_refused;
  wire  [31:0]  rd_data, perf_cycles;
  logic [4:0]   dbg_reg = 0;
  wire  [63:0]  dbg_data;
  wire          uart_tx, uart_idle;
  wire  [15:0]  gpio_out;

  hydra_engine_cpu #(.CACHED(CACHED)) dut (
    .clk(clk), .rst_n(rst_n),
    .eng_valid(eng_valid), .eng_ready(eng_ready), .eng_wd(128'd0), .eng_tag(eng_tag),
    .eng_done(eng_done), .eng_done_tag(eng_done_tag), .job_status(job_status), .tohost(tohost),
    .disp_valid(), .disp_wd(), .disp_hdr(), .disp_taken(1'b0), .disp_status(64'd0),
    .ld_we(ld_we), .ld_addr(ld_addr), .ld_data(ld_data), .ld_refused(ld_refused),
    .rd_addr(14'd0), .rd_data(rd_data), .dbg_reg(dbg_reg), .dbg_data(dbg_data),
    .cfg_we(cfg_we), .cfg_addr(cfg_addr), .cfg_data(cfg_data), .perf_cycles(perf_cycles),
    .uart_tx(uart_tx), .uart_idle(uart_idle), .gpio_out(gpio_out), .gpio_in(16'd0));

  integer errors = 0, checks = 0;
  task automatic check(input bit ok, input string what);
    checks++;
    if (!ok) begin errors++; if (errors < 20) $display("FAIL: %s", what); end
  endtask
  initial begin #50_000_000; $display("FAIL tb_hydra_engine_cpu_pwm: watchdog"); $fatal(1); end

  // runs of equal level on each channel while both are on
  int  rl0 [0:4095], rl1 [0:4095];
  bit  rv0 [0:4095], rv1 [0:4095];
  int  nr0 = 0, nr1 = 0;
  int  others_bad = 0;
  always @(posedge clk) if (rst_n) begin
    if (dut.pwm_en == 2'b11) begin
      if (nr0 == 0 || rv0[nr0 - 1] != gpio_out[5]) begin rv0[nr0] = gpio_out[5]; rl0[nr0] = 1; nr0++; end
      else rl0[nr0 - 1]++;
      if (nr1 == 0 || rv1[nr1 - 1] != gpio_out[6]) begin rv1[nr1] = gpio_out[6]; rl1[nr1] = 1; nr1++; end
      else rl1[nr1 - 1]++;
    end
    if ((gpio_out & ~16'h0060) !== 16'd0) others_bad++;
  end

  string dir;
  reg [7:0] img [0:65535];
  int hi0 [1:2], lo0 [1:2], hi1 [1:2], lo1 [1:2], fd, r;

  task automatic judge(input int c);
    int n, per, bad, want;
    bit last;
    int h1, l1;
    n  = c ? nr1 : nr0;
    h1 = c ? hi1[1] : hi0[1];
    l1 = c ? lo1[1] : lo0[1];
    per = h1 + l1;
    last = c ? (lo1[2] == 0) : (lo0[2] == 0);          // the second phase's level
    bad = 0;
    check(n >= 9, $sformatf("channel %0d: only %0d runs while on", c, n));
    check((c ? rv1[0] : rv0[0]) == (h1 != 0), $sformatf("channel %0d: the first run is not the period's start level", c));
    for (int i = 0; i < n - 1; i++) begin
      bit v = c ? rv1[i] : rv0[i];
      int len = c ? rl1[i] : rl0[i];
      want = v ? h1 : l1;
      if (len != want) begin
        bad++; if (bad <= 4) $display("  channel %0d run %0d: %s for %0d clocks, the model %0d", c, i, v ? "high" : "low", len, want);
      end
    end
    check(bad == 0, $sformatf("channel %0d: %0d runs before the change differ from the model (a period cut short?)", c, bad));
    begin
      bit v = c ? rv1[n - 1] : rv0[n - 1];
      int len = c ? rl1[n - 1] : rl0[n - 1];
      check(v == last && len >= per,
            $sformatf("channel %0d: the last run is %s for %0d clocks, the model %s for a period or more",
                      c, v ? "high" : "low", len, last ? "high" : "low"));
    end
  endtask

  initial begin
    int t, c, ph, h, l;
    if (!$value$plusargs("dir=%s", dir)) begin $display("FAIL: +dir= not given"); $fatal(1); end
    for (int a = 0; a < 65536; a++) img[a] = 8'h00;
    $readmemh({dir, "/prog.hex"}, img);
    fd = $fopen({dir, "/runs.txt"}, "r");
    for (int k = 0; k < 4; k++) begin
      r = $fscanf(fd, "%d %d %d %d", c, ph, h, l);
      if (c == 0) begin hi0[ph] = h; lo0[ph] = l; end
      else        begin hi1[ph] = h; lo1[ph] = l; end
    end
    $fclose(fd);
    repeat (4) @(posedge clk); rst_n = 1; repeat (4) @(posedge clk);
    for (int w = 0; w < 65536 / 4; w++) begin
      @(posedge clk); ld_we <= 1; ld_addr <= 14'(w);
      ld_data <= {img[4*w+3], img[4*w+2], img[4*w+1], img[4*w]};
    end
    @(posedge clk); ld_we <= 0;
    @(posedge clk); cfg_we <= 1; cfg_addr <= 0; cfg_data <= 32'h2000; @(posedge clk); cfg_we <= 0;
    while (!eng_ready) @(posedge clk);
    @(posedge clk); eng_valid <= 1; eng_tag <= 4'd1;
    @(posedge clk); eng_valid <= 0;
    t = 0;
    while (!eng_done) begin
      @(posedge clk); t++;
      if (t > 1_000_000) begin $display("FAIL: the PWM program never halted"); $fatal(1); end
    end
    repeat (4) @(posedge clk);
    check(job_status == 2'd0 && tohost == 64'd1, $sformatf("status %0d TOHOST %0h, expected 0 and 1", job_status, tohost));
    judge(0); judge(1);
    check(others_bad == 0, $sformatf("the other pins left the LEDS register (0) on %0d clocks", others_bad));
    check(gpio_out === 16'd0, "off, the PWM pins are not the LEDS bits (0) again");

    if (errors) begin $display("FAIL tb_hydra_engine_cpu_pwm: %0d of %0d checks", errors, checks); $fatal(1); end
    $display("PASS tb_hydra_engine_cpu_pwm: %s, %0d checks; %0d and %0d runs, period %0d, duties %0d/%0d then %0d/%0d",
             CACHED ? "caches on" : "no caches", checks, nr0, nr1, hi0[1] + lo0[1], hi0[1], hi1[1], hi0[2], hi1[2]);
    $finish;
  end
endmodule
`default_nettype wire
