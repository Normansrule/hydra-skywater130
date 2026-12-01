/*
 * hydra_fpga_sys_harness.sv -- dispatcher + crossbar + engines, on a board
 *
 * Copyright (c) 2026 Aleksander J. Norman
 * SPDX-License-Identifier: Apache-2.0
 *
 * Same bridge as the tile harness, different design behind it: here the
 * crossbar and hardware engines close the calibration loop with no host in
 * it. tools/hydra_host.py drives it unchanged -- the register map is the
 * same -- except that COMP writes are ignored, because the engines complete
 * their own work (see hydra_sys_tile.sv).
 */
`default_nettype none

module hydra_fpga_sys_harness #(
  parameter int CLKS_PER_BIT = 104,
  parameter int HALF         = 8,
  parameter int LAT_FAST     = 30,
  parameter int LAT_SLOW     = 2000
) (
  input  logic       clk,
  input  logic       rst_n,
  input  logic       uart_rx_i,
  output logic       uart_tx_o,
  input  logic [1:0] profile,        // engine latency profile, live
  output logic [7:0] uo_mirror,
  output logic [7:0] uio_mirror,
  output logic       reg_mode_o
);
  logic [7:0] ui_in, ui_sys, uo_out, uio_out, uio_oe;
  logic       tile_rst_n;
  // outputs this image does not use, named so lint sees every pin connected
  logic        nc_mem_we, nc_jb_tx_v;
  logic [1:0]  nc_mem_bank;
  logic [15:0] nc_mem_addr, nc_mem_raddr;
  logic [31:0] nc_mem_wdata;
  logic [7:0]  nc_jb_tx_d;
  logic [31:0] nc_sys_mem_rdata, nc_dbg_32a, nc_dbg_32b;
  logic [15:0] nc_cpu_gpio_out, nc_dbg_16a, nc_dbg_16b;
  logic        nc_sys_mem_refused, nc_cpu_uart_tx;

  hydra_fpga_bridge #(.CLKS_PER_BIT(CLKS_PER_BIT), .HALF(HALF),
                      .DEFAULT_REG(1'b1)) u_bridge (
    .clk(clk), .rst_n(rst_n), .uart_rx_i(uart_rx_i), .uart_tx_o(uart_tx_o),
    .ui_in(ui_in), .uo_out(uo_out), .uio_out(uio_out),
    .tile_rst_n(tile_rst_n),
    // this image has no operand memory port: the bridge's memory outputs go nowhere
    .mem_we(nc_mem_we), .mem_bank(nc_mem_bank), .mem_addr(nc_mem_addr), .mem_wdata(nc_mem_wdata),
    .mem_raddr(nc_mem_raddr),
    .mem_rdata(32'h0), .mem_refused(1'b0),
    // no JTAG host on this image
    .jb_rx_v(1'b0), .jb_rx_d(8'h00), .jb_tx_v(nc_jb_tx_v), .jb_tx_d(nc_jb_tx_d), .jb_tx_full(1'b0),
    .reg_mode_o(reg_mode_o));

  // The system tile reads its latency profile from ui_in[7:6]; the bridge
  // drives those low outside reset, so the board switches supply them.
  always_comb begin
    ui_sys        = ui_in;
    ui_sys[7:6]   = profile;
  end

  hydra_sys_tile #(.LAT_FAST(LAT_FAST), .LAT_SLOW(LAT_SLOW)) u_sys (
    .ui_in(ui_sys), .uo_out(uo_out), .uio_in(8'h00), .uio_out(uio_out),
    .uio_oe(uio_oe), .ena(1'b1), .clk(clk), .rst_n(tile_rst_n),
    // no host memory port and no CPU on this image: their inputs are tied low (left floating before v72)
    .mem_we(1'b0), .mem_bank(2'd0), .mem_addr(16'd0), .mem_wdata(32'd0), .mem_raddr(16'd0),
    .mem_rdata(nc_sys_mem_rdata), .mem_refused(nc_sys_mem_refused),
    .cpu_uart_tx(nc_cpu_uart_tx), .cpu_gpio_out(nc_cpu_gpio_out), .cpu_gpio_in(16'd0),
    .dbg_checksum(nc_dbg_32a), .dbg_tiles(nc_dbg_16a), .dbg_simd_checksum(nc_dbg_32b), .dbg_simd_jobs(nc_dbg_16b));

  assign uo_mirror  = uo_out;
  assign uio_mirror = uio_out;
  wire _unused = &{uio_oe, nc_mem_we, nc_mem_bank, nc_mem_addr, nc_mem_wdata, nc_mem_raddr, nc_jb_tx_v, nc_jb_tx_d,
                   nc_sys_mem_rdata, nc_sys_mem_refused, nc_cpu_uart_tx, nc_cpu_gpio_out, nc_dbg_32a, nc_dbg_32b, nc_dbg_16a, nc_dbg_16b, 1'b0};
endmodule

`default_nettype wire
