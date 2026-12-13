/*
 * hydra_engine_cpu.sv -- the Sixfold RV64 core behind the HYDRA engine contract
 *
 * Copyright (c) 2026 Aleksander J. Norman
 * SPDX-License-Identifier: Apache-2.0
 *
 * Sixfold (Normansrule/sixfold-cpu @ a642bd6, MIT, submodule ext/sixfold-cpu)
 * is a 6-stage RV64IM + Zba/Zbb/Zbs + Zknh core. Its own top level loads its
 * memory with $readmemh from a plusarg, which only a simulator can do, and
 * signals the end of a program with HALTED. This wrapper supplies what an
 * engine needs, without changing a line of Sixfold:
 *
 *   ld_*      the host writes the program and its data into the core's
 *             memory, 32 bits at a time, while the core is not running
 *   rd_*      the host reads memory back (registered, one cycle)
 *   dbg_*     the host reads x0..x31 after a job (Sixfold's debug port)
 *   cfg_*     entry address (default 0x2000, Sixfold's reset vector) and a
 *             cycle limit
 *   eng_*     a descriptor starts the program at the entry address; done is
 *             reported once, with the tag, when the core halts (its TOHOST
 *             write has retired: every older instruction has written back)
 *
 * The CPU keeps its own instruction set. HYDRA submits "run the program at
 * this address", not instructions.
 *
 * MEMORY. 64 KiB. CACHED = 1 (the system tile's default): Sixfold's 4 KiB
 * instruction and data caches over its line-wide block memory, the
 * arrangement of its FPGA system; this is the build that synthesizes.
 * CACHED = 0: one unified array read in the same cycle with both cache hits
 * tied to 1 (Riscv64_top with CACHES_ENABLE = 0), a simulation reference.
 *
 * DEVICES. The machine timer (MTIME, MTIMECMP) as in Riscv64_top, so
 * programs that use timer interrupts behave as in the model. Since v67 the
 * console and LEDs reach pins: a store to PUTCHAR (0x1000_0000) queues the
 * byte for a UART transmitter (8 data bits, no parity, 1 stop bit, UART_DIV
 * clocks per bit) on uart_tx; LEDS (0x1000_0008, 16 bits, byte-merged as in
 * the model) drives gpio_out; BUTTONS (0x1000_0010) reads gpio_in through a
 * two-flop synchroniser. The core never waits for the UART: a full queue
 * drops the byte and counts it, so the core's timing stays the model's.
 * Extra registers, which the model does not have (it reads 0 there):
 *   0x1000_0080 UART_DIV     RW  clocks per bit, 16 bits
 *   0x1000_0088 UART_STATUS  R   [0] busy, [1] queue full, [15:8] dropped
 *   0x1000_0090 UART_RX      R   [7:0] the oldest received byte, [8] a byte
 *                                is waiting, [9] the queue is full,
 *                                [23:16] bytes lost to a full queue,
 *                                [31:24] frames with a bad stop bit
 *                            W   any store: drop the oldest byte
 *   0x1000_0098 IRQ_ENABLE   RW  [0] receive, [1] transmitter idle; reads
 *                                [9:8] the same two conditions, unmasked
 * A program that must not lose bytes polls UART_STATUS[1].
 * The receiver (v73) reads gpio_in[RX_BIT] (GPIO 1 on the chip, beside the
 * transmitter on GPIO 0) through the BUTTONS synchroniser: 8 data bits, no
 * parity, 1 stop bit, at the transmitter's UART_DIV. It confirms the start
 * bit half a bit in, samples each bit at its middle and queues RX_FIFO
 * bytes. After a bad stop bit it waits for the line to go high again, so a
 * break (the line held low) counts once and queues nothing. Reading UART_RX has no side effect (a load the pipeline repeats
 * reads the same value); a store pops. EXTERNAL_INTERRUPT_LINE is the OR of
 * the enabled conditions: it stays high while a byte waits, so a handler
 * pops until UART_RX[8] reads 0. IRQ_ENABLE clears when a job starts.
 *   0x1000_00A0 SPI_CTRL     RW  [0] enable: the controller takes four LEDS
 *                                bits, [1] CS (the pin's level, so 0
 *                                selects), [15:8] clocks per half SCK
 *                                period (0 and 1 act as 1; 4 after reset)
 *   0x1000_00A8 SPI_DATA     W   a store sends [7:0] and receives a byte
 *                                (ignored while busy)
 *                            R   [7:0] the last byte received, [8] busy
 * The SPI controller (v73) is mode 0 (SCK idles low, both sides sample on
 * the rising edge), most significant bit first, one byte per store. While
 * enabled it drives gpio_out[SPI_SCK], [SPI_MOSI] and [SPI_CS] (GPIO 2, 3
 * and 5 on the chip) in place of the LEDS bits and reads MISO from
 * gpio_in[SPI_MISO] (GPIO 4) through the BUTTONS synchroniser, so MISO is
 * read two clocks late: a target that changes MISO on the falling edge is
 * read correctly with 3 or more clocks per half period.
 * Disabled, the three pins are LEDS bits again: a program that keeps a
 * target deselected sets LEDS[SPI_CS] to 1 before it disables the controller.
 *   0x1000_00B0 PWM_CTRL     RW  [0] channel 0 on, [1] channel 1 on
 *   0x1000_00B8 PWM_PERIOD   RW  [15:0] clocks per period (0 acts as 1)
 *   0x1000_00C0 PWM_DUTY     RW  [15:0] channel 0, [31:16] channel 1: clocks
 *                                high per period (at least the period:
 *                                always high; 0: always low)
 * The two PWM channels (v73) share one counter, 0 to PERIOD-1, and drive
 * gpio_out[PWM0] and [PWM1] (GPIO 6 and 7) high while the counter is below
 * their duty, in place of the LEDS bits. A new duty or period takes effect
 * when the counter next wraps, so no period is cut short. Every other
 * device address reads 0, as Sixfold's scratchpad does. The device window is
 * the 4 KiB at 0x1000_0000 (DEVICE WINDOW below): stores there never reach
 * memory.
 *
 * REFUSED, before the core starts (job_status = 1): no program word
 * written since reset; an entry address that is not word aligned or lies
 * outside the memory. A program that does not halt within the cycle limit
 * is stopped and reported with job_status = 2, and the slot is free again.
 */
`default_nettype none

module hydra_engine_cpu #(
  parameter int unsigned TAGW = 4,
  parameter int unsigned MEM_BYTES = 65536,
  // with CACHED = 1: 0 Sixfold's MainMemory (FPGA block RAM), 1 SkyWater 130
  // SRAM macros (sys/rtl/hydra_cpu_sram.sv); SRAM_MODEL = 1 swaps the macros for
  // an equivalent model (FPGA, Verilator)
  parameter bit          SRAM = 1'b0,
  // with CACHED = 1: sets per way in each of Sixfold's caches. 64 is Sixfold's
  // default (4 KiB each); the chip uses 16 (1 KiB each), Sixfold's "compact" build
  parameter int unsigned CACHE_SETS = 64,
  parameter bit          SRAM_MODEL = 1'b0,
  // 0  memory read in the same cycle, no caches (Riscv64_top with
  //    CACHES_ENABLE = 0): the simulation arrangement
  // 1  Sixfold's own instruction and data caches over a line-wide block
  //    memory (its fpga/rtl/Main_Memory.sv, the arrangement its FPGA system
  //    uses): synthesizable, block RAM on an FPGA, SRAM macros on a chip
  parameter bit          CACHED = 1'b0,
  parameter int unsigned MISS_LATENCY = 10,
  // the console UART: clocks per bit after reset, and the queue depth (a
  // power of two)
  parameter int unsigned UART_DIV  = 16,
  parameter int unsigned UART_FIFO = 16,
  // the receiver (v73): the gpio_in bit it reads and its queue depth (a power of two)
  parameter int unsigned RX_BIT    = 1,
  parameter int unsigned RX_FIFO   = 4,
  // the SPI controller (v73): the gpio_out bits it drives and the gpio_in bit it reads
  parameter int unsigned SPI_SCK   = 1,
  parameter int unsigned SPI_MOSI  = 2,
  parameter int unsigned SPI_CS    = 4,
  parameter int unsigned SPI_MISO  = 4,
  // the PWM channels (v73): the gpio_out bits they drive
  parameter int unsigned PWM0      = 5,
  parameter int unsigned PWM1      = 6
) (
  input  wire              clk,
  input  wire              rst_n,

  input  wire              eng_valid,
  output logic             eng_ready,
  input  wire [127:0]      eng_wd,
  input  wire [TAGW-1:0]   eng_tag,
  output logic             eng_done,
  output logic [TAGW-1:0]  eng_done_tag,
  output logic [1:0]       job_status,     // 0 halted normally, 1 refused, 2 cycle limit
  output logic [63:0]      tohost,         // Sixfold's TOHOST value of the last job
  // the dispatch port (v3.12): the running program hands work to the
  // scheduler through memory-mapped registers (see DISPATCH PORT below)
  output logic             disp_valid,     // a descriptor waits for the scheduler
  output logic [127:0]     disp_wd,
  output logic [63:0]      disp_hdr,
  input  wire              disp_taken,     // taken (accepted or refused) this cycle
  input  wire  [63:0]      disp_status,    // counters kept by the system tile

  input  wire              ld_we,
  input  wire [13:0]       ld_addr,        // word address
  input  wire [31:0]       ld_data,
  output logic             ld_refused,
  input  wire [13:0]       rd_addr,
  output logic [31:0]      rd_data,         // one cycle after rd_addr
  input  wire [4:0]        dbg_reg,
  output wire [63:0]       dbg_data,

  input  wire              cfg_we,
  input  wire              cfg_addr,       // 0 entry address, 1 cycle limit
  input  wire [31:0]       cfg_data,

  output logic [31:0]      perf_cycles,    // cycles from the core leaving reset to HALTED

  // devices on pins (v67)
  output logic             uart_tx,        // idle high
  output wire              uart_idle,      // queue empty and nothing shifting
  output wire  [15:0]      gpio_out,       // the LEDS register, or the SPI pins while it is enabled
  input  wire  [15:0]      gpio_in         // the BUTTONS register, synchronised here
);
  // Sixfold's own device addresses, the values of its const_pkg MMIO_*. Named
  // DEV_* so that they do not hide Sixfold's names, which its files import
  // into the compilation unit (Verilator VARHIDDEN); make cpu-uart, cpu and
  // the timer programs run against Sixfold's model, so a value that drifted
  // from it fails there. The MMIO_* registers below are HYDRA's additions.
  localparam logic [63:0] DEV_PUTCHAR   = 64'h0000_0000_1000_0000;
  localparam logic [63:0] DEV_LEDS      = 64'h0000_0000_1000_0008;
  localparam logic [63:0] DEV_BUTTONS   = 64'h0000_0000_1000_0010;
  localparam logic [63:0] DEV_MTIME     = 64'h0000_0000_1000_0058;
  localparam logic [63:0] DEV_MTIMECMP  = 64'h0000_0000_1000_0060;
  localparam logic [63:0] MMIO_UART_DIV = 64'h0000_0000_1000_0080;
  localparam logic [63:0] MMIO_UART_ST  = 64'h0000_0000_1000_0088;
  localparam logic [63:0] MMIO_UART_RX  = 64'h0000_0000_1000_0090;
  localparam logic [63:0] MMIO_IRQ_EN   = 64'h0000_0000_1000_0098;
  localparam logic [63:0] MMIO_SPI_CTRL = 64'h0000_0000_1000_00A0;
  localparam logic [63:0] MMIO_SPI_DATA = 64'h0000_0000_1000_00A8;
  localparam logic [63:0] MMIO_PWM_CTRL = 64'h0000_0000_1000_00B0;
  localparam logic [63:0] MMIO_PWM_PER  = 64'h0000_0000_1000_00B8;
  localparam logic [63:0] MMIO_PWM_DUTY = 64'h0000_0000_1000_00C0;
  // DEVICE WINDOW. Sixfold's device page is the 256 bytes at 0x1000_0000;
  // HYDRA's registers reach beyond it (the dispatch port at 0x1000_0100), so
  // the wrapper treats the whole 4 KiB at 0x1000_0000 as devices: a store
  // there never reaches memory and a load there never reads it. Before v73
  // only the 256-byte page was excluded, and every dispatch-port store also
  // wrote the RAM under its low 16 address bits (0x100..0x11F; make
  // systile-disp, step 4).
  localparam logic [63:0] DEV_BASE      = 64'h0000_0000_1000_0000;
  // DISPATCH PORT. 64-bit registers in Sixfold's device page:
  //   0x1000_0100 DESC_LO  W  descriptor [63:0]
  //   0x1000_0108 DESC_HI  W  descriptor [127:64]
  //   0x1000_0110 HDR      W  the ABI version 2 header
  //   0x1000_0118 SUBMIT   W  any store: offer the descriptor to the scheduler
  //   0x1000_0120 STATUS   R  [0] still waiting, [15:8] refused, [19:16] last
  //                          refusal code, [31:24] dispatched, [47:32] completed,
  //                          [63:48] tags still outstanding (the system tile's counts)
  // A store to SUBMIT while one is still waiting is ignored: STATUS[0] says
  // when the port is free again. The CPU itself is never eligible for work it
  // submits, so a program cannot wait on a job queued behind itself.
  localparam logic [63:0] MMIO_DESC_LO  = 64'h0000_0000_1000_0100;
  localparam logic [63:0] MMIO_DESC_HI  = 64'h0000_0000_1000_0108;
  localparam logic [63:0] MMIO_HDR      = 64'h0000_0000_1000_0110;
  localparam logic [63:0] MMIO_SUBMIT   = 64'h0000_0000_1000_0118;
  localparam logic [63:0] MMIO_STATUS   = 64'h0000_0000_1000_0120;
  localparam logic [1:0]  ST_OK = 2'd0, ST_REFUSED = 2'd1, ST_LIMIT = 2'd2;

  // ---- job sequencing ------------------------------------------------------
  // C_HALTED: the core is frozen, not reset, so the host can read its
  // registers back through the debug port; a new job resets it first.
  typedef enum logic [1:0] { C_IDLE, C_START, C_RUN, C_HALTED } st_e;
  st_e st;
  logic        loaded;
  logic [31:0] entry, limit, count;
  logic [TAGW-1:0] tag_q;
  wire  HALTED;
  wire [63:0] csr_tohost;

  assign eng_ready = (st == C_IDLE) || (st == C_HALTED);
  wire accept    = eng_valid && eng_ready;
  wire malformed = !loaded || (entry[1:0] != 2'd0) || (entry >= MEM_BYTES);
  wire core_reset = (st == C_IDLE) || (st == C_START);   // frozen, not reset, once halted
  wire host_owns  = eng_ready && !accept;

  // ---- memory ------------------------------------------------------------------
  wire [63:0] icache_addr, dcache_addr, dcache_din;
  wire [7:0]  dcache_we;
  wire        dcache_re;
  wire [31:0] icache_dout;
  wire        icache_hit, dcache_hit;
  wire        icache_invalidate; // fence.i in EXECUTE: the instruction cache empties at this edge
  // Sixfold's SRAM_CACHES path (81e447d on): the edges the core's FETCH2 and MEMORY data registers load, and the
  // caches' answers to them. The core here keeps SRAM_CACHES = 0, so it reads its own registers and these are
  // connected as Sixfold's Riscv64_top.sv connects them, ready for a build with the arrays in SRAM.
  wire        icache_capture, dcache_capture;
  wire [31:0] icache_dout_late;
  wire [63:0] dcache_dout_late;
  wire [63:0] mem_dout;
  wire        is_dev = (dcache_addr[63:12] == DEV_BASE[63:12]);
  wire        host_we = ld_we && host_owns;
  wire        core_store_ok = (st == C_RUN) && !HALTED && !is_dev;

  // machine timer, reset with the core, as in Riscv64_top
  logic [63:0] mtime, mtimecmp;
  always_ff @(posedge clk) begin
    if (core_reset) begin
      mtime <= 64'd0; mtimecmp <= '1;
    end else begin
      mtime <= mtime + 64'd1;
      if (dcache_addr == DEV_MTIMECMP)
        for (int b = 0; b < 8; b++) if (dcache_we[b]) mtimecmp[8*b +: 8] <= dcache_din[8*b +: 8];
    end
  end

  // ---- the dispatch port ------------------------------------------------------
  wire disp_store = (st == C_RUN) && !HALTED && (dcache_we != 8'd0);
  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      disp_valid <= 1'b0; disp_wd <= '0; disp_hdr <= '0;
    end else begin
      if (disp_taken) disp_valid <= 1'b0;
      if (disp_store) begin
        for (int b = 0; b < 8; b++) if (dcache_we[b]) begin
          if (dcache_addr == MMIO_DESC_LO) disp_wd[8*b +: 8]      <= dcache_din[8*b +: 8];
          if (dcache_addr == MMIO_DESC_HI) disp_wd[64 + 8*b +: 8] <= dcache_din[8*b +: 8];
          if (dcache_addr == MMIO_HDR)     disp_hdr[8*b +: 8]     <= dcache_din[8*b +: 8];
        end
        if (dcache_addr == MMIO_SUBMIT && !disp_valid) disp_valid <= 1'b1;
      end
    end
  end
  // ---- console UART, LEDs and buttons (v67) ----------------------------------
  // A store is in Execute for exactly one cycle (Sixfold's dcache_we is gated
  // by EXECUTE_VALID and FREEZE, and nothing holds a store in Execute), so
  // each PUTCHAR store queues exactly one byte.
  localparam int QW = $clog2(UART_FIFO);
  wire dev_store = disp_store;
  logic [7:0]    uq [UART_FIFO];
  logic [QW:0]   uq_wp, uq_rp;
  logic [15:0]   uart_div;
  logic [7:0]    uart_dropped;
  logic [9:0]    tx_shift;          // stop, 8 data bits LSB first, start
  logic [3:0]    tx_bits;           // bits still to send
  logic [15:0]   tx_count;
  logic [1:0][15:0] btn_sync;
  logic [15:0]   leds_q;            // the LEDS register
  wire uq_empty = (uq_wp == uq_rp);
  wire uq_full  = (uq_wp[QW-1:0] == uq_rp[QW-1:0]) && (uq_wp[QW] != uq_rp[QW]);
  wire put_now  = dev_store && (dcache_addr == DEV_PUTCHAR) && dcache_we[0];
  assign uart_idle = uq_empty && (tx_bits == 4'd0);
  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      uq_wp <= '0; uq_rp <= '0; uart_div <= 16'(UART_DIV); uart_dropped <= '0;
      tx_shift <= '1; tx_bits <= '0; tx_count <= '0; uart_tx <= 1'b1;
      leds_q <= '0; btn_sync <= '0;
    end else begin
      btn_sync <= {btn_sync[0], gpio_in};
      if (put_now) begin
        if (uq_full) uart_dropped <= uart_dropped + {7'd0, uart_dropped != 8'hFF};
        else begin uq[uq_wp[QW-1:0]] <= dcache_din[7:0]; uq_wp <= uq_wp + 1'b1; end
      end
      if (dev_store && dcache_addr == MMIO_UART_DIV) begin
        if (dcache_we[0]) uart_div[7:0]  <= dcache_din[7:0];
        if (dcache_we[1]) uart_div[15:8] <= dcache_din[15:8];
      end
      if (dev_store && dcache_addr == DEV_LEDS) begin
        if (dcache_we[0]) leds_q[7:0]  <= dcache_din[7:0];
        if (dcache_we[1]) leds_q[15:8] <= dcache_din[15:8];
      end
      // the transmitter: load a frame when idle, shift one bit per uart_div clocks
      if (tx_bits == 4'd0) begin
        if (!uq_empty) begin
          tx_shift <= {1'b1, uq[uq_rp[QW-1:0]], 1'b0};
          uq_rp <= uq_rp + 1'b1; tx_bits <= 4'd10; tx_count <= '0;
        end
      end else if (tx_count + 16'd1 >= uart_div) begin
        tx_count <= '0; tx_shift <= {1'b1, tx_shift[9:1]}; tx_bits <= tx_bits - 4'd1;
      end else tx_count <= tx_count + 16'd1;
      uart_tx <= (tx_bits == 4'd0) ? 1'b1 : tx_shift[0];
    end
  end

  // ---- the console receiver and the external interrupt (v73) ---------------
  localparam int RW = $clog2(RX_FIFO);
  logic [7:0]  rq [RX_FIFO];
  logic [RW:0] rq_wp, rq_rp;
  logic        rx_on;               // inside a frame
  logic        rx_brk;              // a bad stop bit: wait for the line to go high
  logic [3:0]  rx_n;                // 0 start bit, 1..8 data bits, 9 stop bit
  logic [15:0] rx_cnt;
  logic [7:0]  rx_sh, rx_lost, rx_bad;
  logic [1:0]  irq_en;
  wire rx_pin   = btn_sync[1][RX_BIT];
  wire rq_empty = (rq_wp == rq_rp);
  wire rq_full  = (rq_wp[RW-1:0] == rq_rp[RW-1:0]) && (rq_wp[RW] != rq_rp[RW]);
  wire rx_pop   = dev_store && (dcache_addr == MMIO_UART_RX) && !rq_empty;
  wire [15:0] rx_span = (rx_n == 4'd0) ? {1'b0, uart_div[15:1]} : uart_div;   // half a bit to the start bit's middle
  wire [1:0]  irq_pend = {uart_idle, !rq_empty};
  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      rq_wp <= '0; rq_rp <= '0; rx_on <= 1'b0; rx_brk <= 1'b0; rx_n <= '0; rx_cnt <= '0;
      rx_sh <= '0; rx_lost <= '0; rx_bad <= '0; irq_en <= '0;
    end else begin
      if (rx_pop) rq_rp <= rq_rp + 1'b1;
      if (rx_brk) begin
        if (rx_pin) rx_brk <= 1'b0;
      end else if (!rx_on) begin
        if (!rx_pin) begin rx_on <= 1'b1; rx_n <= 4'd0; rx_cnt <= '0; end
      end else if (rx_cnt + 16'd1 >= rx_span) begin
        rx_cnt <= '0;
        if (rx_n == 4'd0) begin
          if (rx_pin) rx_on <= 1'b0;                  // a glitch, not a start bit
          else rx_n <= 4'd1;
        end else if (rx_n != 4'd9) begin
          rx_sh <= {rx_pin, rx_sh[7:1]}; rx_n <= rx_n + 4'd1;
        end else begin
          rx_on <= 1'b0;
          if (!rx_pin) begin rx_bad <= rx_bad + {7'd0, rx_bad != 8'hFF}; rx_brk <= 1'b1; end
          else if (rq_full) rx_lost <= rx_lost + {7'd0, rx_lost != 8'hFF};
          else begin rq[rq_wp[RW-1:0]] <= rx_sh; rq_wp <= rq_wp + 1'b1; end
        end
      end else rx_cnt <= rx_cnt + 16'd1;
      if (core_reset) irq_en <= '0;
      else if (dev_store && dcache_addr == MMIO_IRQ_EN && dcache_we[0]) irq_en <= dcache_din[1:0];
    end
  end
  wire ext_irq = |(irq_en & irq_pend);

  // ---- the SPI controller (v73) ---------------------------------------------
  logic        spi_en, spi_cs, spi_busy, spi_sck;
  logic [7:0]  spi_div, spi_cnt, spi_tx, spi_rx;
  logic [2:0]  spi_n;               // bits done in this byte
  wire spi_miso  = btn_sync[1][SPI_MISO];
  wire spi_go    = dev_store && (dcache_addr == MMIO_SPI_DATA) && dcache_we[0] && !spi_busy;
  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      spi_en <= 1'b0; spi_cs <= 1'b1; spi_div <= 8'd4; spi_busy <= 1'b0; spi_sck <= 1'b0;
      spi_cnt <= '0; spi_tx <= '0; spi_rx <= '0; spi_n <= '0;
    end else begin
      if (dev_store && dcache_addr == MMIO_SPI_CTRL) begin
        if (dcache_we[0]) begin spi_en <= dcache_din[0]; spi_cs <= dcache_din[1]; end
        if (dcache_we[1]) spi_div <= dcache_din[15:8];
      end
      if (spi_go) begin
        spi_busy <= 1'b1; spi_tx <= dcache_din[7:0]; spi_n <= '0; spi_cnt <= '0; spi_sck <= 1'b0;
      end else if (spi_busy) begin
        if (spi_cnt + 8'd1 >= spi_div) begin
          spi_cnt <= '0;
          if (!spi_sck) begin
            spi_sck <= 1'b1; spi_rx <= {spi_rx[6:0], spi_miso};       // rising edge: sample
          end else begin
            spi_sck <= 1'b0; spi_tx <= {spi_tx[6:0], 1'b0};           // falling edge: next bit out
            spi_n <= spi_n + 3'd1;
            if (spi_n == 3'd7) spi_busy <= 1'b0;
          end
        end else spi_cnt <= spi_cnt + 8'd1;
      end
    end
  end
  // ---- two PWM channels (v73) ----------------------------------------------
  logic [1:0]  pwm_en;
  logic [15:0] pwm_per, pwm_d0, pwm_d1;           // as written
  logic [15:0] pwm_per_q, pwm_d0_q, pwm_d1_q;     // in use: loaded when the counter wraps
  logic [15:0] pwm_cnt;
  logic [1:0]  pwm_out;
  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      pwm_en <= '0; pwm_per <= '0; pwm_d0 <= '0; pwm_d1 <= '0;
      pwm_per_q <= '0; pwm_d0_q <= '0; pwm_d1_q <= '0; pwm_cnt <= '0; pwm_out <= '0;
    end else begin
      if (dev_store && dcache_addr == MMIO_PWM_CTRL && dcache_we[0]) pwm_en <= dcache_din[1:0];
      if (dev_store && dcache_addr == MMIO_PWM_PER) begin
        if (dcache_we[0]) pwm_per[7:0]  <= dcache_din[7:0];
        if (dcache_we[1]) pwm_per[15:8] <= dcache_din[15:8];
      end
      if (dev_store && dcache_addr == MMIO_PWM_DUTY) begin
        if (dcache_we[0]) pwm_d0[7:0]  <= dcache_din[7:0];
        if (dcache_we[1]) pwm_d0[15:8] <= dcache_din[15:8];
        if (dcache_we[2]) pwm_d1[7:0]  <= dcache_din[23:16];
        if (dcache_we[3]) pwm_d1[15:8] <= dcache_din[31:24];
      end
      if (pwm_en == 2'b00) begin
        pwm_cnt <= '0; pwm_per_q <= pwm_per; pwm_d0_q <= pwm_d0; pwm_d1_q <= pwm_d1;
        pwm_out <= {pwm_d1 != 16'd0, pwm_d0 != 16'd0};            // the value at count 0, ready for enable
      end else begin
        if (pwm_cnt + 16'd1 >= pwm_per_q) begin
          pwm_cnt <= '0; pwm_per_q <= pwm_per; pwm_d0_q <= pwm_d0; pwm_d1_q <= pwm_d1;
          pwm_out <= {pwm_en[1] && (pwm_d1 != 16'd0), pwm_en[0] && (pwm_d0 != 16'd0)};
        end else begin
          pwm_cnt <= pwm_cnt + 16'd1;
          pwm_out <= {pwm_en[1] && (pwm_cnt + 16'd1 < pwm_d1_q), pwm_en[0] && (pwm_cnt + 16'd1 < pwm_d0_q)};
        end
      end
    end
  end

  logic [15:0] spi_pins;
  always_comb begin
    spi_pins = leds_q;
    spi_pins[SPI_SCK]  = spi_sck;
    spi_pins[SPI_MOSI] = spi_tx[7];
    spi_pins[SPI_CS]   = spi_cs;
  end
  logic [15:0] pins;
  always_comb begin
    pins = spi_en ? spi_pins : leds_q;
    if (pwm_en[0]) pins[PWM0] = pwm_out[0];
    if (pwm_en[1]) pins[PWM1] = pwm_out[1];
  end
  assign gpio_out = pins;

  wire [63:0] dev_dout = (dcache_addr == DEV_MTIME) ? mtime
                       : (dcache_addr == DEV_BUTTONS) ? {48'd0, btn_sync[1]}
                       : (dcache_addr == MMIO_UART_DIV) ? {48'd0, uart_div}
                       : (dcache_addr == MMIO_UART_ST) ? {48'd0, uart_dropped, 6'd0, uq_full, !uart_idle}
                       : (dcache_addr == MMIO_UART_RX) ? {32'd0, rx_bad, rx_lost, 6'd0, rq_full, !rq_empty,
                                                          rq_empty ? 8'd0 : rq[rq_rp[RW-1:0]]}
                       : (dcache_addr == MMIO_IRQ_EN) ? {54'd0, irq_pend, 6'd0, irq_en}
                       : (dcache_addr == MMIO_SPI_CTRL) ? {48'd0, spi_div, 6'd0, spi_cs, spi_en}
                       : (dcache_addr == MMIO_SPI_DATA) ? {55'd0, spi_busy, spi_rx}
                       : (dcache_addr == MMIO_PWM_CTRL) ? {62'd0, pwm_en}
                       : (dcache_addr == MMIO_PWM_PER) ? {48'd0, pwm_per}
                       : (dcache_addr == MMIO_PWM_DUTY) ? {32'd0, pwm_d1, pwm_d0}
                       : (dcache_addr == DEV_MTIMECMP) ? mtimecmp
                       : (dcache_addr == MMIO_STATUS) ? {disp_status[63:1], disp_valid} : 64'd0;
  wire [63:0] dcache_dout = (dcache_addr == DEV_MTIME || dcache_addr == DEV_MTIMECMP ||
                             dcache_addr == MMIO_STATUS || dcache_addr == DEV_BUTTONS ||
                             dcache_addr == MMIO_UART_DIV || dcache_addr == MMIO_UART_ST ||
                             dcache_addr == MMIO_UART_RX || dcache_addr == MMIO_IRQ_EN ||
                             dcache_addr == MMIO_SPI_CTRL || dcache_addr == MMIO_SPI_DATA ||
                             dcache_addr == MMIO_PWM_CTRL || dcache_addr == MMIO_PWM_PER ||
                             dcache_addr == MMIO_PWM_DUTY) ? dev_dout : mem_dout;

  generate
    if (!CACHED) begin : g_flat
      logic [7:0] mem [MEM_BYTES];
      wire [15:0] ia = icache_addr[15:0];
      wire [15:0] da = {dcache_addr[15:3], 3'b000};
      assign icache_dout = {mem[ia + 16'd3], mem[ia + 16'd2], mem[ia + 16'd1], mem[ia]};
      assign icache_hit  = 1'b1;
      assign dcache_hit  = 1'b1;
      assign mem_dout = is_dev ? 64'd0 :
          {mem[da + 16'd7], mem[da + 16'd6], mem[da + 16'd5], mem[da + 16'd4],
           mem[da + 16'd3], mem[da + 16'd2], mem[da + 16'd1], mem[da]};
      always_ff @(posedge clk) begin
        if (host_we)
          for (int b = 0; b < 4; b++) mem[{ld_addr, 2'b00} + 16'(b)] <= ld_data[8*b +: 8];
        else if (core_store_ok)
          for (int b = 0; b < 8; b++) if (dcache_we[b]) mem[da + 16'(b)] <= dcache_din[8*b +: 8];
        rd_data <= {mem[{rd_addr, 2'b11}], mem[{rd_addr, 2'b10}], mem[{rd_addr, 2'b01}], mem[{rd_addr, 2'b00}]};
      end
      assign icache_dout_late = 32'd0;
      assign dcache_dout_late = 64'd0;
      wire _unused_capture = &{1'b0, icache_capture, dcache_capture};
    end else begin : g_cached
      // Sixfold's caches and its block memory, as in its Sixfold_System.sv.
      // The host shares the memory's one write port and its data refill
      // read port, and only while the core is not running.
      wire [63:0] irefill_addr, drefill_addr;
      wire [255:0] irefill_line, drefill_line;
      wire [63:0] cache_data, cache_data_late;
      InstructionCache #(.MISS_LATENCY(MISS_LATENCY), .SETS(CACHE_SETS)) u_icache (
        .clk(clk), .reset(core_reset || icache_invalidate), .FREEZE(HALTED),
        .FETCH_ADDRESS(icache_addr), .INSTRUCTION(icache_dout), .HIT(icache_hit),
        .REFILL_ADDRESS(irefill_addr), .REFILL_LINE(irefill_line),
        .CAPTURE(icache_capture), .INSTRUCTION_LATE(icache_dout_late));
      DataCache #(.MISS_LATENCY(MISS_LATENCY), .SETS(CACHE_SETS)) u_dcache (
        .clk(clk), .reset(core_reset), .FREEZE(HALTED),
        .LOAD_REQUEST(dcache_re), .ADDRESS(dcache_addr), .WRITE_MASK(dcache_we), .WRITE_DATA(dcache_din),
        .READ_DATA(cache_data), .HIT(dcache_hit),
        .REFILL_ADDRESS(drefill_addr), .REFILL_LINE(drefill_line),
        .CAPTURE(dcache_capture), .READ_DATA_LATE(cache_data_late));
      assign mem_dout = is_dev ? 64'd0 : cache_data;
      // a device read answers 0 here, so the late data is 0 when the captured load was a device's (Sixfold's top
      // keeps IS_DEVICE_LATE the same way)
      logic is_dev_late;
      always_ff @(posedge clk) if (dcache_capture) is_dev_late <= is_dev;
      assign dcache_dout_late = is_dev_late ? 64'd0 : cache_data_late;
      // host words are 32 bits: put one in its doubleword lane
      wire [15:0] host_byte = {ld_addr, 2'b00};
      wire [15:0] w_addr = host_we ? {host_byte[15:3], 3'b000} : dcache_addr[15:0];
      wire [7:0]  w_mask = host_we ? (host_byte[2] ? 8'hF0 : 8'h0F) : (core_store_ok ? dcache_we : 8'h00);
      wire [63:0] w_data = host_we ? {ld_data, ld_data} : dcache_din;
      wire [15:0] rd_byte = {rd_addr, 2'b00};
      wire [15:0] d_refill = (st == C_RUN) ? drefill_addr[15:0] : rd_byte;
      // programs live in the low 64 KiB; host words are 32-bit aligned
      wire _unused_hi = &{1'b0, irefill_addr[63:16], drefill_addr[63:16], host_byte[1:0]};
      if (SRAM) begin : g_sram
        hydra_cpu_sram #(.LINES(MEM_BYTES / 32), .MACROS(!SRAM_MODEL)) u_mem (
          .clk(clk), .WRITE_ADDRESS(w_addr), .WRITE_MASK(w_mask), .WRITE_DATA(w_data),
          .INSTRUCTION_REFILL_ADDRESS(irefill_addr[15:0]), .INSTRUCTION_REFILL_LINE(irefill_line),
          .DATA_REFILL_ADDRESS(d_refill), .DATA_REFILL_LINE(drefill_line), .check_en(st == C_RUN));
      end else begin : g_bram
        MainMemory #(.LINES(MEM_BYTES / 32)) u_mem (
          .clk(clk), .WRITE_ADDRESS(w_addr), .WRITE_MASK(w_mask), .WRITE_DATA(w_data),
          .INSTRUCTION_REFILL_ADDRESS(irefill_addr[15:0]), .INSTRUCTION_REFILL_LINE(irefill_line),
          .DATA_REFILL_ADDRESS(d_refill), .DATA_REFILL_LINE(drefill_line));
      end
      // the line arrives the cycle after its address; pick the host's word
      logic [2:0] rd_word_q;
      always_ff @(posedge clk) rd_word_q <= rd_byte[4:2];
      assign rd_data = drefill_line[32*rd_word_q +: 32];
    end
  endgenerate
  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) ld_refused <= 1'b0; else ld_refused <= ld_we && !host_owns;

  // ---- the core, unchanged -------------------------------------------------------
  // Sixfold's trace port is for its own testbenches; nothing here reads it, so
  // it lands on named wires and is consumed below (no empty pin connections).
  wire [5:0]  tr_valid;
  wire [63:0] tr_f1_pc, tr_f2_pc, tr_dec_pc, tr_ex_pc, tr_mem_pc, tr_wb_pc;
  wire        tr_load_stall, tr_flush, tr_redirect, tr_md_stall, tr_imiss, tr_dmiss;
  wire _unused_trace = &{1'b0, tr_valid, tr_f1_pc, tr_f2_pc, tr_dec_pc, tr_ex_pc, tr_mem_pc, tr_wb_pc,
                         tr_load_stall, tr_flush, tr_redirect, tr_md_stall, tr_imiss, tr_dmiss};
  Riscv64 #(
    .GSHARE_HISTORY_BITS(6), .BTB_ENABLE(1'b1), .RAS_ENABLE(1'b1), .PRECISE_LOAD_STALL(1'b1),
    .ITERATIVE_MULTIPLY_DIVIDE(1'b1), .TOURNAMENT_PREDICTOR(1'b1), .ZIFENCEI(1'b1),
    .XCOMPUTE(1'b1) // the packed byte and halfword instructions (Sixfold 81e447d), as every build of its model has
  ) u_core (
    .clk(clk), .reset(core_reset), .BRANCH_PREDICTION_ENABLE(1'b1),
    .RESET_VECTOR({32'd0, entry}),
    .TIMER_INTERRUPT_LINE(mtime >= mtimecmp), .EXTERNAL_INTERRUPT_LINE(ext_irq),
    .dcache_addr(dcache_addr), .icache_addr(icache_addr), .dcache_we(dcache_we),
    .dcache_din(dcache_din), .dcache_dout(dcache_dout), .icache_dout(icache_dout),
    .icache_hit(icache_hit), .icache_invalidate(icache_invalidate), .dcache_re(dcache_re), .dcache_hit(dcache_hit),
    .icache_capture(icache_capture), .dcache_capture(dcache_capture),
    .icache_dout_late(icache_dout_late), .dcache_dout_late(dcache_dout_late),
    .csr(csr_tohost), .HALTED(HALTED),
    .DEBUG_REGISTER_ADDRESS(dbg_reg), .DEBUG_REGISTER_DATA(dbg_data),
    .TRACE_VALID(tr_valid), .TRACE_FETCH1_PC(tr_f1_pc), .TRACE_FETCH2_PC(tr_f2_pc),
    .TRACE_DECODE_PC(tr_dec_pc), .TRACE_EXECUTE_PC(tr_ex_pc), .TRACE_MEMORY_PC(tr_mem_pc),
    .TRACE_WRITEBACK_PC(tr_wb_pc), .TRACE_LOAD_STALL(tr_load_stall), .TRACE_FLUSH(tr_flush),
    .TRACE_REDIRECT(tr_redirect), .TRACE_MULTIPLY_DIVIDE_STALL(tr_md_stall),
    .TRACE_INSTRUCTION_MISS(tr_imiss), .TRACE_DATA_MISS(tr_dmiss));

  // ---- sequencing ------------------------------------------------------------------
  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      st <= C_IDLE; loaded <= 1'b0; entry <= 32'h2000; limit <= 32'd4_000_000; count <= '0;
      tag_q <= '0; eng_done <= 1'b0; eng_done_tag <= '0; job_status <= ST_OK; tohost <= '0;
      perf_cycles <= '0;
    end else begin
      eng_done <= 1'b0;
      if (host_we) loaded <= 1'b1;
      if (cfg_we && eng_ready) begin
        if (cfg_addr) limit <= cfg_data; else entry <= cfg_data;
      end
      unique case (st)
        C_IDLE, C_HALTED: if (accept) begin
          tag_q <= eng_tag;
          if (malformed) begin
            eng_done <= 1'b1; eng_done_tag <= eng_tag; job_status <= ST_REFUSED;
          end else st <= C_START;
        end
        C_START: begin count <= '0; st <= C_RUN; end   // one more cycle of reset: a clean start
        C_RUN: begin
          count <= count + 32'd1;
          if (HALTED) begin
            eng_done <= 1'b1; eng_done_tag <= tag_q; job_status <= ST_OK;
            tohost <= csr_tohost; perf_cycles <= count; st <= C_HALTED;
          end else if (count + 32'd1 >= limit) begin
            eng_done <= 1'b1; eng_done_tag <= tag_q; job_status <= ST_LIMIT;
            tohost <= '0; perf_cycles <= count; st <= C_IDLE;
          end
        end
        default: st <= C_IDLE;
      endcase
    end
  end

  wire _unused = &{eng_wd, dcache_re, disp_status[0], 1'b0};   // STATUS[0] is the port's own waiting bit
endmodule

`default_nettype wire
