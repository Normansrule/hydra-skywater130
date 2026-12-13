// =============================================================================
// tb_hydra_engine_cpu_spi.sv -- the CPU's SPI controller (v73)
// =============================================================================
// A mode 0 SPI target lives here on the pins: it records what arrives on MOSI
// and answers on MISO with the bytes sys/tb/spi_model.py chose. The program
// (tools/cpu_spi_prog.mjs) sends 16 bytes in one CS frame and folds what came
// back into a0 and a1. Checked against the model: the bytes received, a0, a1,
// one frame of 128 rising edges, SCK low whenever CS is high, the half period
// of the first and of the last byte, and the LEDS bits back when disabled.
//
//   +dir=<dir>   prog.hex, resp.hex, mosi.hex, info.txt
// =============================================================================
`timescale 1ns/1ps
`default_nettype none
module tb_hydra_engine_cpu_spi;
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
  logic         miso = 1'b0;

  hydra_engine_cpu #(.CACHED(CACHED)) dut (
    .clk(clk), .rst_n(rst_n),
    .eng_valid(eng_valid), .eng_ready(eng_ready), .eng_wd(128'd0), .eng_tag(eng_tag),
    .eng_done(eng_done), .eng_done_tag(eng_done_tag), .job_status(job_status), .tohost(tohost),
    .disp_valid(), .disp_wd(), .disp_hdr(), .disp_taken(1'b0), .disp_status(64'd0),
    .ld_we(ld_we), .ld_addr(ld_addr), .ld_data(ld_data), .ld_refused(ld_refused),
    .rd_addr(14'd0), .rd_data(rd_data), .dbg_reg(dbg_reg), .dbg_data(dbg_data),
    .cfg_we(cfg_we), .cfg_addr(cfg_addr), .cfg_data(cfg_data), .perf_cycles(perf_cycles),
    .uart_tx(uart_tx), .uart_idle(uart_idle), .gpio_out(gpio_out), .gpio_in({11'd0, miso, 4'd0}));

  wire sck = gpio_out[1], mosi = gpio_out[2], cs_n = gpio_out[4];

  integer errors = 0, checks = 0;
  task automatic check(input bit ok, input string what);
    checks++;
    if (!ok) begin errors++; if (errors < 20) $display("FAIL: %s", what); end
  endtask
  initial begin #50_000_000; $display("FAIL tb_hydra_engine_cpu_spi: watchdog"); $fatal(1); end

  string dir;
  reg [7:0] img [0:65535];
  reg [7:0] resp [0:63], want_mosi [0:63], got_mosi [0:63];
  int  n, half_first, half_last, fd, r;
  logic [63:0] want_a0, want_a1;

  // ---- the target --------------------------------------------------------------
  int frames = 0, rises = 0, nbytes = 0, bitn = 0, sck_while_idle = 0;
  int hi_start, hi_len [0:127];
  logic [7:0] sh_in, sh_out;
  always @(negedge cs_n) if (dut.spi_en === 1'b1) begin    // disabled, the pin is a LEDS bit again
    frames++; bitn = 0; sh_out = resp[nbytes]; miso <= sh_out[7];
  end
  always @(posedge sck) begin
    if (cs_n !== 1'b0) sck_while_idle++;
    else begin
      sh_in = {sh_in[6:0], mosi};
      hi_start = $time;
      rises++; bitn++;
      if (bitn == 8) begin got_mosi[nbytes] = sh_in; nbytes++; bitn = 0; end
    end
  end
  always @(negedge sck) if (cs_n === 1'b0) begin
    if (rises <= 128) hi_len[rises - 1] = ($time - hi_start) / 10;
    if (bitn == 0) sh_out = resp[nbytes]; else sh_out = {sh_out[6:0], 1'b0};
    miso <= sh_out[7];
  end
  always @(posedge clk) if (rst_n && cs_n === 1'b1 && sck !== 1'b0 && dut.spi_en) sck_while_idle++;

  initial begin
    logic [63:0] a0, a1;
    int t;
    if (!$value$plusargs("dir=%s", dir)) begin $display("FAIL: +dir= not given"); $fatal(1); end
    for (int a = 0; a < 65536; a++) img[a] = 8'h00;
    $readmemh({dir, "/prog.hex"}, img);
    $readmemh({dir, "/resp.hex"}, resp); $readmemh({dir, "/mosi.hex"}, want_mosi);
    fd = $fopen({dir, "/info.txt"}, "r");
    r = $fscanf(fd, "%d %h %h %d %d", n, want_a0, want_a1, half_first, half_last);
    $fclose(fd);
    repeat (4) @(posedge clk); rst_n = 1; repeat (4) @(posedge clk);
    check(gpio_out === 16'd0, "the pins are not the LEDS register (0) after reset");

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
      if (t > 1_000_000) begin $display("FAIL: the SPI program never halted"); $fatal(1); end
    end
    @(posedge clk);
    check(job_status == 2'd0 && tohost == 64'd1, $sformatf("status %0d TOHOST %0h, expected 0 and 1", job_status, tohost));
    dbg_reg = 5'd10; #1; a0 = dbg_data;
    dbg_reg = 5'd11; #1; a1 = dbg_data;
    check(a0 == want_a0, $sformatf("a0 %0h, the model %0h: the bytes read back differ", a0, want_a0));
    check(a1 == want_a1, $sformatf("a1 %0h, the model %0h: the bytes read back differ or are out of order", a1, want_a1));
    check(frames == 1, $sformatf("%0d CS frames, expected 1", frames));
    check(rises == 8 * n, $sformatf("%0d rising SCK edges in the frame, expected %0d", rises, 8 * n));
    check(nbytes == n, $sformatf("the target received %0d bytes, expected %0d", nbytes, n));
    for (int i = 0; i < n && i < nbytes; i++)
      check(got_mosi[i] === want_mosi[i], $sformatf("MOSI byte %0d: %02x, the model %02x", i, got_mosi[i], want_mosi[i]));
    check(sck_while_idle == 0, $sformatf("SCK high %0d times with CS high", sck_while_idle));
    check(hi_len[0] == half_first, $sformatf("first half period %0d clocks, expected %0d", hi_len[0], half_first));
    check(hi_len[8 * n - 1] == half_last, $sformatf("last half period %0d clocks, expected %0d", hi_len[8 * n - 1], half_last));
    check(gpio_out === 16'd0, "after the program disables it the pins are not the LEDS register (0) again");

    if (errors) begin $display("FAIL tb_hydra_engine_cpu_spi: %0d of %0d checks", errors, checks); $fatal(1); end
    $display("PASS tb_hydra_engine_cpu_spi: %s, %0d checks; %0d bytes each way in one frame, half periods %0d and %0d clocks",
             CACHED ? "caches on" : "no caches", checks, n, hi_len[0], hi_len[8 * n - 1]);
    $finish;
  end
endmodule
`default_nettype wire
