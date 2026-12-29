/*
 * Copyright (c) 2026 a1lk0r
 * SPDX-License-Identifier: Apache-2.0
 *
 * Host port: SPI target, mode 0, MSB first, oversampled by clk.
 * Frame: command {write, space[2:0], engine[3:0]}, address, data...
 */
`default_nettype none

module pe_host (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        sck,
    input  wire        mosi,
    input  wire        cs_n,
    output reg         miso,
    output reg  [2:0]  space,
    output reg  [3:0]  eng,
    output reg  [7:0]  addr,
    output reg  [15:0] wdata,     // registers and FIFO use the low byte
    output reg         wr,        // one cycle, wdata/addr valid
    output reg         rd_done,   // one cycle, the host has read a byte that was valid
    output reg         rd_low,    // reading the low half of a 16-bit word
    input  wire [7:0]  rdata,
    input  wire        rvalid     // the FIFO being read has a byte
);
  localparam SP_IMEM = 3'd1;

  reg [2:0] sck_q;
  reg [1:0] mosi_q, cs_q;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) begin
      sck_q <= 3'd0; mosi_q <= 2'd0; cs_q <= 2'b11;
    end else begin
      sck_q  <= {sck_q[1:0], sck};
      mosi_q <= {mosi_q[0], mosi};
      cs_q   <= {cs_q[0], cs_n};
    end
  wire rise = (sck_q[2:1] == 2'b01);
  wire fall = (sck_q[2:1] == 2'b10);

  reg [1:0] state;            // 0 command, 1 address, 2 data
  reg [2:0] cnt;
  reg [6:0] sh_in;
  reg [7:0] sh_out;
  reg       is_wr, hi_done, bump;
  reg       rd_ok;            // sh_out was loaded with a valid byte
  reg [2:0] load;             // delay line: gives a synchronous memory time to answer
  wire [7:0] byte_in = {sh_in, mosi_q[1]};
  wire       byte_end = rise & (cnt == 3'd7);
  wire       imem = (space == SP_IMEM);

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      state <= 2'd0; cnt <= 3'd0; sh_in <= 7'd0; sh_out <= 8'd0; miso <= 1'b0;
      is_wr <= 1'b0; hi_done <= 1'b0; bump <= 1'b0; load <= 3'd0;
      rd_ok <= 1'b0;
      space <= 3'd0; eng <= 4'd0; addr <= 8'd0; wdata <= 16'd0;
      wr <= 1'b0; rd_done <= 1'b0; rd_low <= 1'b0;
    end else begin
      wr      <= 1'b0;
      rd_done <= 1'b0;
      bump    <= 1'b0;
      load    <= {load[1:0], 1'b0};
      if (bump) addr <= addr + 8'd1;
      if (load[1]) begin
        sh_out <= rdata;
        rd_ok  <= rvalid;
      end

      if (cs_q[1]) begin
        state <= 2'd0; cnt <= 3'd0; hi_done <= 1'b0; rd_low <= 1'b0;
        load <= 3'd0; miso <= 1'b0; sh_out <= 8'd0;
      end else begin
        if (fall) begin
          miso   <= sh_out[7];
          sh_out <= {sh_out[6:0], 1'b0};
        end
        if (rise) begin
          cnt   <= cnt + 3'd1;
          sh_in <= byte_in[6:0];
        end
        if (byte_end)
          case (state)
            2'd0: begin
              {is_wr, space, eng} <= byte_in;
              state <= 2'd1;
            end
            2'd1: begin
              addr  <= byte_in;
              state <= 2'd2;
              if (!is_wr) load[0] <= 1'b1;
            end
            default:
              if (is_wr) begin
                wdata   <= {wdata[7:0], byte_in};
                hi_done <= imem & ~hi_done;
                if (!imem | hi_done) begin
                  wr   <= 1'b1;
                  bump <= 1'b1;     // address advances after the write
                end
              end else begin
                rd_done <= rd_ok;   // a byte that came too late for this read stays
                load[0] <= 1'b1;
                rd_low  <= imem & ~rd_low;
                if (!imem | rd_low) addr <= addr + 8'd1;
              end
          endcase
      end
    end
  end

  wire _unused = &{load[2], 1'b0};
endmodule
