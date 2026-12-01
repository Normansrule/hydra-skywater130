/*
 * hydra_fpga_two_harness.sv -- dispatcher with BOTH real engines
 *
 * Copyright (c) 2026 Aleksander J. Norman
 * SPDX-License-Identifier: Apache-2.0
 *
 * Same bridge, same register map; engine 2 is the systolic array instead of
 * a latency model. Retune its cost row over the serial port (PARAM, setup
 * cost 64 -> 2) and the dispatcher starts sending matrix multiplies to real
 * hardware. Operands come from the adapter's pattern generator until a
 * direct memory access engine exists.
 */
`default_nettype none

module hydra_fpga_two_harness #(
  parameter int CLKS_PER_BIT = 104,
  parameter int HALF         = 8
) (
  input  logic       clk,
  input  logic       rst_n,
  input  logic       uart_rx_i,
  output logic       uart_tx_o,
  input  logic [1:0] profile,
  output logic [7:0] uo_mirror,
  output logic [7:0] uio_mirror,
  output logic       reg_mode_o
);
  logic [7:0] ui_in, ui_sys, uo_out, uio_out, uio_oe;
  logic       tile_rst_n;
  // outputs this image does not use, named so lint sees every pin connected
  logic        nc_mem_we;
  logic [1:0]  nc_mem_bank;
  logic [15:0] nc_mem_addr, nc_mem_raddr;
  logic [31:0] nc_mem_wdata;
  logic        nc_jb_tx_v;
  logic [7:0]  nc_jb_tx_d;
  logic [31:0] nc_sys_mem_rdata;
  logic [15:0] nc_cpu_gpio_out;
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

  always_comb begin
    ui_sys      = ui_in;
    ui_sys[7:6] = profile;
  end

  wire [31:0] checksum, simd_checksum;
  wire [15:0] tiles, simd_jobs;

  hydra_sys_tile #(.TPU_ENGINE(1), .SIMD_ENGINE(1)) u_sys (
    .ui_in(ui_sys), .uo_out(uo_out), .uio_in(8'h00), .uio_out(uio_out),
    .uio_oe(uio_oe), .ena(1'b1), .clk(clk), .rst_n(tile_rst_n),
    .dbg_checksum(checksum), .dbg_tiles(tiles),
    .dbg_simd_checksum(simd_checksum), .dbg_simd_jobs(simd_jobs),
    // no host memory port and no CPU on this image: their inputs are tied low (left floating before v72)
    .mem_we(1'b0), .mem_bank(2'd0), .mem_addr(16'd0), .mem_wdata(32'd0), .mem_raddr(16'd0),
    .mem_rdata(nc_sys_mem_rdata), .mem_refused(nc_sys_mem_refused),
    .cpu_uart_tx(nc_cpu_uart_tx), .cpu_gpio_out(nc_cpu_gpio_out), .cpu_gpio_in(16'd0));

  // The switches choose what the lights show. Every checksum must reach a
  // pin or synthesis deletes the engine behind it -- that is how the first
  // "TPU image" ended up with no multipliers in it.
  //   00, 01  status byte
  //   10      vector unit checksum
  //   11      array checksum
  assign uo_mirror  = (profile == 2'b11) ? checksum[7:0] :
                      (profile == 2'b10) ? simd_checksum[7:0] : uo_out;
  assign uio_mirror = (profile == 2'b11) ? tiles[7:0] :
                      (profile == 2'b10) ? simd_jobs[7:0] : uio_out;
  wire _unused = &{uio_oe, checksum[31:8], simd_checksum[31:8], tiles[15:8], simd_jobs[15:8],
                   nc_mem_we, nc_mem_bank, nc_mem_addr, nc_mem_wdata, nc_mem_raddr, nc_jb_tx_v, nc_jb_tx_d,
                   nc_sys_mem_rdata, nc_sys_mem_refused, nc_cpu_uart_tx, nc_cpu_gpio_out, 1'b0};
endmodule

`default_nettype wire
