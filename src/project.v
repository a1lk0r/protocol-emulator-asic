/*
 * Copyright (c) 2026 a1lk0r
 * SPDX-License-Identifier: Apache-2.0
 *
 * Programmable protocol emulator: ENGINES timed pin engines behind one SPI host port.
 */
`default_nettype none

module tt_um_a1lk0r_protocol_emulator #(
    parameter ENGINES = 2,        // 1 to 8
    parameter AW      = 7         // log2 of instructions per engine, at most 8
) (
    input  wire [7:0] ui_in,    // Dedicated inputs
    output wire [7:0] uo_out,   // Dedicated outputs
    input  wire [7:0] uio_in,   // IOs: Input path
    output wire [7:0] uio_out,  // IOs: Output path
    output wire [7:0] uio_oe,   // IOs: Enable path (active high: 0=input, 1=output)
    input  wire       ena,      // always 1 when the design is powered, so you can ignore it
    input  wire       clk,      // clock
    input  wire       rst_n     // reset_n - low to reset
);
  localparam SP_REG = 3'd0, SP_IMEM = 3'd1, SP_FIFO = 3'd2;
  localparam [3:0] VERSION = 4'd1;
  localparam [3:0] N_ENG = ENGINES;

  // Release reset synchronously.
  reg [1:0] rst_q;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) rst_q <= 2'b00;
    else        rst_q <= {rst_q[0], 1'b1};
  wire rst_i = rst_q[1];

  // Two-flop synchroniser for every input pin.
  reg [15:0] pins_m, pins_s;
  always @(posedge clk or negedge rst_i)
    if (!rst_i) begin
      pins_m <= 16'd0; pins_s <= 16'd0;
    end else begin
      pins_m <= {ui_in, uio_in};
      pins_s <= pins_m;
    end

  // Host port on ui[2:0] and uo[0].
  wire        miso, h_wr, h_rd_done, h_rd_low;
  wire [2:0]  h_space;
  wire [3:0]  h_eng;
  wire [7:0]  h_addr;
  wire [15:0] h_wdata;
  wire [8*ENGINES-1:0]  e_rdata;
  wire [ENGINES-1:0]    e_rvalid;
  wire [16*ENGINES-1:0] e_out, e_oe;
  reg  [7:0]  h_rdata;

  pe_host host (
      .clk(clk), .rst_n(rst_i),
      .sck(ui_in[0]), .mosi(ui_in[1]), .cs_n(ui_in[2]), .miso(miso),
      .space(h_space), .eng(h_eng), .addr(h_addr), .wdata(h_wdata),
      .wr(h_wr), .rd_done(h_rd_done), .rd_low(h_rd_low), .rdata(h_rdata),
      .rvalid(|e_rvalid)
  );

  integer k;
  always @(*) begin
    h_rdata = 8'd0;
    for (k = 0; k < ENGINES; k = k + 1)
      h_rdata = h_rdata | e_rdata[8*k +: 8];
  end

  // Pins are merged with OR; each engine only reaches the pins in its mask.
  reg [15:0] out_or, oe_or;
  always @(*) begin
    out_or = 16'd0;
    oe_or  = 16'd0;
    for (k = 0; k < ENGINES; k = k + 1) begin
      out_or = out_or | e_out[16*k +: 16];
      oe_or  = oe_or  | e_oe[16*k +: 16];
    end
  end
  assign uio_out = out_or[7:0];
  assign uio_oe  = oe_or[7:0];
  assign uo_out  = {out_or[15:9], miso};

  genvar g;
  generate
    for (g = 0; g < ENGINES; g = g + 1) begin : eng
      wire sel    = (h_eng == g);
      wire wr_sel = h_wr & (sel | h_eng == 4'd15);   // 15 writes to all engines
      wire wr_reg = wr_sel & h_space == SP_REG;

      reg        run, overflow;
      reg [15:0] mask;
      wire       flush = wr_reg & h_addr == 8'd0 & h_wdata[1];

      wire [AW-1:0] fetch_addr, pc;
      wire          fetch_en;
      wire [15:0]   ir, p_out, p_oe;
      wire          halted, illegal, late;
      wire          rx_valid, rx_ready, rx_pop, tx_valid, tx_ready, tx_push;
      wire [7:0]    rx_data, tx_din, tx_dout;
      wire          rx_push = wr_sel & h_space == SP_FIFO;

      always @(posedge clk or negedge rst_i)
        if (!rst_i) begin
          run <= 1'b0; mask <= 16'd0; overflow <= 1'b0;
        end else begin
          if (wr_reg & h_addr == 8'd0) run <= h_wdata[0];
          if (wr_reg & h_addr == 8'd2) mask[7:0]  <= h_wdata[7:0];
          if (wr_reg & h_addr == 8'd3) mask[15:8] <= h_wdata[7:0];
          if (flush) overflow <= 1'b0;
          else if (rx_push & ~rx_ready) overflow <= 1'b1;
        end

      // The host reaches the memory only while the engine is stopped.
      pe_imem #(.AW(AW)) imem (
          .clk(clk),
          .we(wr_sel & h_space == SP_IMEM & ~run),
          .waddr(h_addr[AW-1:0]), .wdata(h_wdata),
          .re(fetch_en),
          .raddr(run ? fetch_addr : h_addr[AW-1:0]), .rdata(ir)
      );

      pe_fifo rx_fifo (
          .clk(clk), .rst_n(rst_i), .flush(flush),
          .push(rx_push), .din(h_wdata[7:0]), .pop(rx_pop),
          .dout(rx_data), .valid(rx_valid), .ready(rx_ready)
      );
      pe_fifo tx_fifo (
          .clk(clk), .rst_n(rst_i), .flush(flush),
          .push(tx_push), .din(tx_din), .pop(sel & h_rd_done & h_space == SP_FIFO),
          .dout(tx_dout), .valid(tx_valid), .ready(tx_ready)
      );

      pe_engine #(.AW(AW)) core (
          .clk(clk), .rst_n(rst_i), .run(run),
          .fetch_addr(fetch_addr), .fetch_en(fetch_en), .ir(ir),
          .pins(pins_s), .pin_out(p_out), .pin_oe(p_oe),
          .rx_valid(rx_valid), .rx_data(rx_data), .rx_pop(rx_pop),
          .tx_ready(tx_ready), .tx_data(tx_din), .tx_push(tx_push),
          .pc(pc), .halted(halted), .illegal(illegal), .late(late)
      );
      assign e_out[16*g +: 16] = p_out & mask;
      assign e_oe[16*g +: 16]  = p_oe & mask;

      reg [7:0] rd;
      always @(*) begin
        rd = 8'd0;
        case (h_space)
          SP_REG:
            case (h_addr)
              8'd0: rd = {7'd0, run};
              8'd1: rd = {1'b0, overflow, illegal, tx_valid, ~rx_ready, late, halted, run};
              8'd2: rd = mask[7:0];
              8'd3: rd = mask[15:8];
              8'd4: rd = {{(8-AW){1'b0}}, pc};
              8'd5: rd = {VERSION, N_ENG};
              default: rd = 8'd0;
            endcase
          SP_IMEM: rd = h_rd_low ? ir[7:0] : ir[15:8];
          SP_FIFO: rd = tx_valid ? tx_dout : 8'd0;
          default: rd = 8'd0;
        endcase
      end
      assign e_rdata[8*g +: 8] = sel ? rd : 8'd0;
      assign e_rvalid[g]       = sel & tx_valid;
    end
  endgenerate

  wire _unused = &{ena, h_addr, out_or[8], oe_or[15:8], 1'b0};
endmodule
