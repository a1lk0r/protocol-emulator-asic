/*
 * Copyright (c) 2026 a1lk0r
 * SPDX-License-Identifier: Apache-2.0
 */
`default_nettype none

// Instruction memory: one write port, one synchronous read port.
// The interface matches a single-port SRAM because writes only happen while halted.
module pe_imem #(
    parameter AW = 7
) (
    input  wire          clk,
    input  wire          we,
    input  wire [AW-1:0] waddr,
    input  wire [15:0]   wdata,
    input  wire          re,
    input  wire [AW-1:0] raddr,
    output reg  [15:0]   rdata
);
  reg [15:0] mem [0:(1<<AW)-1];
  always @(posedge clk) begin
    if (we) mem[waddr] <= wdata;
    if (re) rdata <= mem[raddr];
  end
endmodule

// Small first-word-fall-through FIFO.
module pe_fifo #(
    parameter LOG2 = 2
) (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       flush,
    input  wire       push,
    input  wire [7:0] din,
    input  wire       pop,
    output wire [7:0] dout,
    output wire       valid,
    output wire       ready
);
  reg [7:0] mem [0:(1<<LOG2)-1];
  reg [LOG2:0] wp, rp;
  assign valid = (wp != rp);
  assign ready = ~(wp[LOG2] != rp[LOG2] & wp[LOG2-1:0] == rp[LOG2-1:0]);
  assign dout  = mem[rp[LOG2-1:0]];
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      wp <= 0; rp <= 0;
    end else if (flush) begin
      wp <= 0; rp <= 0;
    end else begin
      if (push & ready) wp <= wp + 1'b1;
      if (pop & valid)  rp <= rp + 1'b1;
    end
  end
  always @(posedge clk) if (push & ready) mem[wp[LOG2-1:0]] <= din;
endmodule
