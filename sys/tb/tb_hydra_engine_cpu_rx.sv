// =============================================================================
// tb_hydra_engine_cpu_rx.sv -- the CPU's console receiver and its interrupt (v73)
// =============================================================================
// Bytes go in on gpio_in[1] as a UART frame stream; what the programs print
// comes back on uart_tx, decoded here. Programs: tools/cpu_rx_prog.mjs
// (assembled by Sixfold's assembler). Expected values: sys/tb/uart_rx_model.py,
// written from the register map, not from this RTL.
//
//   +dir=<dir>   poll/prog.hex, irq/prog.hex, pre/a_rx/a_tx/b_rx/b_tx.hex, info.txt
//
//   1. no job running: a frame whose stop bit is low, followed by a break
//      (the line held low); a one-clock glitch; then six bytes that nobody
//      pops: the queue keeps four, counts two lost and one bad stop bit
//   2. the polling program: its first UART_RX read must be the model's word;
//      it prints the queued bytes and a sentence sent with gaps, case-swapped
//   3. the interrupt-driven program: a sentence sent back to back must come
//      back whole, through an interrupt handler that checks mcause
// =============================================================================
`timescale 1ns/1ps
`default_nettype none
module tb_hydra_engine_cpu_rx;
  parameter bit CACHED = 1'b0;
  logic clk = 0, rst_n = 0;
  always #5 clk = ~clk;
  localparam int UDIV = 4;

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
  logic         rx_line = 1'b1;

  hydra_engine_cpu #(.CACHED(CACHED), .UART_DIV(UDIV), .UART_FIFO(128)) dut (
    .clk(clk), .rst_n(rst_n),
    .eng_valid(eng_valid), .eng_ready(eng_ready), .eng_wd(128'd0), .eng_tag(eng_tag),
    .eng_done(eng_done), .eng_done_tag(eng_done_tag), .job_status(job_status), .tohost(tohost),
    .disp_valid(), .disp_wd(), .disp_hdr(), .disp_taken(1'b0), .disp_status(64'd0),
    .ld_we(ld_we), .ld_addr(ld_addr), .ld_data(ld_data), .ld_refused(ld_refused),
    .rd_addr(14'd0), .rd_data(rd_data), .dbg_reg(dbg_reg), .dbg_data(dbg_data),
    .cfg_we(cfg_we), .cfg_addr(cfg_addr), .cfg_data(cfg_data), .perf_cycles(perf_cycles),
    .uart_tx(uart_tx), .uart_idle(uart_idle), .gpio_out(gpio_out), .gpio_in({14'd0, rx_line, 1'b0}));

  integer errors = 0, checks = 0;
  task automatic check(input bit ok, input string what);
    checks++;
    if (!ok) begin errors++; if (errors < 20) $display("FAIL: %s", what); end
  endtask
  initial begin #200_000_000; $display("FAIL tb_hydra_engine_cpu_rx: watchdog"); $fatal(1); end

  // ---- what the programs print, decoded from uart_tx ------------------------
  logic [7:0] got [0:1023];
  int         n_got = 0, tx_errors = 0;
  initial begin : tx_decode
    logic [7:0] b;
    forever begin
      @(negedge uart_tx);
      repeat (UDIV / 2) @(posedge clk);
      if (uart_tx !== 1'b0) tx_errors++;
      else begin
        for (int i = 0; i < 8; i++) begin repeat (UDIV) @(posedge clk); b[i] = uart_tx; end
        repeat (UDIV) @(posedge clk);
        if (uart_tx !== 1'b1) tx_errors++;
        got[n_got] = b; n_got++;
      end
    end
  end

  // ---- the line into the receiver ---------------------------------------------
  task automatic bit_time(input logic v);
    rx_line <= v; repeat (UDIV) @(posedge clk);
  endtask
  task automatic send(input logic [7:0] b, input bit good_stop = 1'b1);
    bit_time(1'b0);
    for (int i = 0; i < 8; i++) bit_time(b[i]);
    bit_time(good_stop);
  endtask

  string dir;
  reg [7:0] img_poll [0:65535], img_irq [0:65535];
  reg [7:0] pre [0:63], a_rx [0:255], a_tx [0:255], b_rx [0:255], b_tx [0:255];
  int  n_pre, n_a, n_b, n_atx, n_btx, fd, r;
  logic [63:0] want_word;

  task automatic load(input bit irq);
    for (int w = 0; w < 65536 / 4; w++) begin
      @(posedge clk); ld_we <= 1; ld_addr <= 14'(w);
      ld_data <= irq ? {img_irq[4*w+3], img_irq[4*w+2], img_irq[4*w+1], img_irq[4*w]}
                     : {img_poll[4*w+3], img_poll[4*w+2], img_poll[4*w+1], img_poll[4*w]};
    end
    @(posedge clk); ld_we <= 0;
  endtask
  task automatic launch(input logic [3:0] tag);
    while (!eng_ready) @(posedge clk);
    @(posedge clk); eng_valid <= 1; eng_tag <= tag;
    @(posedge clk); eng_valid <= 0;
  endtask
  task automatic wait_done(input string what);
    int t = 0;
    while (!eng_done) begin
      @(posedge clk); t++;
      if (t > 3_000_000) begin $display("FAIL: %s never halted", what); $fatal(1); end
    end
    @(posedge clk);
  endtask
  task automatic reg_of(input int i, output logic [63:0] v);
    dbg_reg = 5'(i); #1; v = dbg_data;
  endtask
  task automatic drain();
    int t = 0;
    while (!uart_idle && t < 1_000_000) begin @(posedge clk); t++; end
    repeat (UDIV * 12) @(posedge clk);
  endtask
  task automatic compare_tx(input string what, input int n, input bit irq);
    int bad = 0;
    check(tx_errors == 0, $sformatf("%s: %0d framing errors on uart_tx", what, tx_errors));
    check(n_got == n, $sformatf("%s: printed %0d bytes, the model %0d", what, n_got, n));
    for (int i = 0; i < n && i < n_got; i++)
      if (got[i] !== (irq ? b_tx[i] : a_tx[i])) begin
        bad++; if (bad <= 4) $display("  %s byte %0d: %02x, the model %02x", what, i, got[i], irq ? b_tx[i] : a_tx[i]);
      end
    check(bad == 0, $sformatf("%s: %0d printed bytes differ from the model", what, bad));
  endtask

  initial begin
    logic [63:0] a0, a1, a2;
    if (!$value$plusargs("dir=%s", dir)) begin $display("FAIL: +dir= not given"); $fatal(1); end
    for (int a = 0; a < 65536; a++) begin img_poll[a] = 8'h00; img_irq[a] = 8'h00; end
    $readmemh({dir, "/poll/prog.hex"}, img_poll);
    $readmemh({dir, "/irq/prog.hex"}, img_irq);
    $readmemh({dir, "/pre.hex"}, pre);  $readmemh({dir, "/a_rx.hex"}, a_rx); $readmemh({dir, "/a_tx.hex"}, a_tx);
    $readmemh({dir, "/b_rx.hex"}, b_rx); $readmemh({dir, "/b_tx.hex"}, b_tx);
    fd = $fopen({dir, "/info.txt"}, "r");
    r = $fscanf(fd, "%d %d %d %h %d %d", n_pre, n_a, n_b, want_word, n_atx, n_btx);
    $fclose(fd);
    repeat (4) @(posedge clk); rst_n = 1; repeat (8) @(posedge clk);

    // 1. no job: a bad stop bit then a break, a glitch, six unpopped bytes
    send(8'h55, 1'b0);
    repeat (3) bit_time(1'b0);                  // the break
    repeat (4) bit_time(1'b1);
    rx_line <= 1'b0; @(posedge clk); rx_line <= 1'b1;   // one clock low
    repeat (4) bit_time(1'b1);
    for (int i = 0; i < n_pre; i++) send(pre[i]);
    repeat (4) bit_time(1'b1);
    check(dut.ext_irq === 1'b0, "the external interrupt is high with nothing enabled");

    // 2. the polling program, with a gap of two bit times between bytes
    load(1'b0);
    @(posedge clk); cfg_we <= 1; cfg_addr <= 0; cfg_data <= 32'h2000; @(posedge clk); cfg_we <= 0;
    n_got = 0; tx_errors = 0;
    launch(4'd1);
    fork
      begin repeat (3000) @(posedge clk); for (int i = 0; i < n_a; i++) begin send(a_rx[i]); repeat (2) bit_time(1'b1); end end
      wait_done("the polling program");
    join
    check(job_status == 2'd0 && tohost == 64'd1, $sformatf("poll: status %0d TOHOST %0h, expected 0 and 1", job_status, tohost));
    reg_of(10, a0); reg_of(11, a1); reg_of(12, a2);
    check(a2 == want_word, $sformatf("poll: UART_RX read %08h, the model %08h", a2, want_word));
    check(a0 == 64'(n_atx), $sformatf("poll: a0 %0d bytes printed, the model %0d", a0, n_atx));
    check(a1 == 64'd0, "poll: a1 not 0");
    drain();
    compare_tx("poll", n_atx, 1'b0);

    // 3. the interrupt-driven program, the bytes back to back
    load(1'b1);
    n_got = 0; tx_errors = 0;
    launch(4'd2);
    fork
      begin repeat (3000) @(posedge clk); for (int i = 0; i < n_b; i++) send(b_rx[i]); end
      wait_done("the interrupt-driven program");
    join
    check(job_status == 2'd0 && tohost == 64'd1, $sformatf("irq: status %0d TOHOST %0h, expected 0 and 1 (3: wrong mcause)", job_status, tohost));
    reg_of(10, a0); reg_of(11, a1);
    check(a0 == 64'(n_btx), $sformatf("irq: a0 %0d bytes printed, the model %0d", a0, n_btx));
    check(a1 >= 64'd1 && a1 <= 64'(n_b), $sformatf("irq: %0d interrupts taken for %0d bytes", a1, n_b));
    drain();
    compare_tx("irq", n_btx, 1'b1);

    if (errors) begin $display("FAIL tb_hydra_engine_cpu_rx: %0d of %0d checks", errors, checks); $fatal(1); end
    $display("PASS tb_hydra_engine_cpu_rx: %s, %0d checks; %0d bytes polled, %0d by interrupt (%0d interrupts)",
             CACHED ? "caches on" : "no caches", checks, n_atx, n_btx, a1);
    $finish;
  end
endmodule
`default_nettype wire
