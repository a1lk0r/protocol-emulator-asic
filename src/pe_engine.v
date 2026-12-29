/*
 * Copyright (c) 2026 a1lk0r
 * SPDX-License-Identifier: Apache-2.0
 *
 * Timed pin engine. Every instruction takes one cycle unless it stalls.
 * Any instruction may carry the S bit: it then executes on the next timer tick.
 * See docs/isa.md for the instruction set.
 */
`default_nettype none

module pe_engine #(
    parameter AW = 7
) (
    input  wire          clk,
    input  wire          rst_n,
    input  wire          run,         // 0 holds the engine in its initial state
    // instruction memory (synchronous read)
    output wire [AW-1:0] fetch_addr,
    output wire          fetch_en,    // 0 keeps the current instruction
    input  wire [15:0]   ir,
    // pins: 0-7 bidirectional, 8-15 dedicated
    input  wire [15:0]   pins,        // already synchronised
    output reg  [15:0]   pin_out,
    output reg  [15:0]   pin_oe,
    // host -> engine FIFO
    input  wire          rx_valid,
    input  wire [7:0]    rx_data,
    output wire          rx_pop,
    // engine -> host FIFO
    input  wire          tx_ready,
    output wire [7:0]    tx_data,
    output wire          tx_push,
    // status
    output reg  [AW-1:0] pc,
    output reg           halted,
    output reg           illegal,
    output reg           late
);

  localparam OP_SYS = 4'd0, OP_PINS = 4'd1, OP_OUT = 4'd2, OP_IN = 4'd3,
             OP_WAIT = 4'd4, OP_JMP = 4'd5, OP_DJNZ = 4'd6, OP_TST = 4'd7,
             OP_LDI = 4'd8, OP_ALU = 4'd9, OP_IMM = 4'd10, OP_FIFO = 4'd11,
             OP_TMR = 4'd12;

  reg active;                 // first instruction has been fetched
  reg [15:0] r [0:3];
  reg flag;
  reg [AW-1:0] link;
  reg [15:0] pins_prev;
  reg [15:0] period, timer;
  reg due;                    // a tick has happened and nobody used it yet
  reg s_done;                 // S already satisfied for the stalled instruction

  wire [3:0]  op  = ir[15:12];
  wire        s   = ir[11];
  wire [1:0]  rd  = ir[10:9];
  wire [15:0] rdv = r[rd];
  wire [15:0] rsv = r[ir[8:7]];
  wire [3:0]  pin = ir[3:0];
  wire        pin_v = pins[pin];

  // ---- timer and stall logic ----
  wire tick    = (timer == 16'd1);
  wire avail   = due | tick;
  wire go      = active & ~halted;
  wire s_need  = go & s & ~s_done;
  wire s_ok    = ~s | s_done | avail;

  wire wait_match = (pin_v == ir[10]) & (~ir[9] | (pins_prev[pin] != ir[10]));
  wire wait_tmo   = ir[8] & avail & ~s_need;
  wire is_push    = ir[8];
  wire fifo_ok    = is_push ? tx_ready : rx_valid;

  reg op_ok;
  always @(*) begin
    case (op)
      OP_WAIT: op_ok = wait_match | wait_tmo;
      OP_FIFO: op_ok = fifo_ok | ir[6];
      default: op_ok = 1'b1;
    endcase
  end

  wire done    = go & s_ok & op_ok;
  wire consume = (s_need & avail) | (done & op == OP_WAIT & wait_tmo & ~wait_match);

  // ---- illegal encodings stop the engine ----
  wire bad = (op > OP_TMR) | (op == OP_SYS & ir[10:9] != 2'd0)
                           | (op == OP_ALU & ir[6:4] == 3'd7);

  // ---- next pc ----
  wire [AW-1:0] pc_inc = pc + 1'b1;
  wire [15:0]   rd_dec = rdv - 16'd1;
  reg taken;
  always @(*) begin
    case (ir[10:8])
      3'd0: taken = 1'b1;
      3'd1: taken = flag;
      3'd2: taken = ~flag;
      3'd3: taken = ~rx_valid;
      3'd4: taken = ~tx_ready;
      3'd5: taken = late;
      default: taken = 1'b1;  // CALL, RET
    endcase
  end
  // The fetch address is the slowest path in the chip: it ends in a 128-way read. It therefore
  // assumes that the instruction completes; on a stall, fetch_en keeps ir and pc instead.
  // For DJNZ, "is this register 1" is worked out per register before rd selects one.
  wire [3:0] is_one = {r[3] == 16'd1, r[2] == 16'd1, r[1] == 16'd1, r[0] == 16'd1};
  wire jump = (op == OP_JMP & taken) | (op == OP_DJNZ & ~is_one[rd]);
  wire ret  = ir[13] == 1'b0 & ir[10:8] == 3'd7;    // OP_JMP rather than OP_DJNZ
  wire [AW-1:0] npc = ~jump ? pc_inc : ret ? link : ir[AW-1:0];
  assign fetch_addr = active ? npc : {AW{1'b0}};
  assign fetch_en   = done | ~active;

  // ---- FIFO handshakes ----
  assign rx_pop  = done & op == OP_FIFO & ~is_push & rx_valid;
  assign tx_push = done & op == OP_FIFO &  is_push & tx_ready;
  assign tx_data = ir[7] ? rdv[15:8] : rdv[7:0];

  // ---- ALU ----
  reg [15:0] alu;
  always @(*) begin
    case (ir[6:3])
      4'd0: alu = rsv;
      4'd1: alu = rdv + rsv;
      4'd2: alu = rdv - rsv;
      4'd3: alu = rdv & rsv;
      4'd4: alu = rdv | rsv;
      4'd5: alu = rdv ^ rsv;
      4'd6: alu = {rsv[14:0], 1'b0};
      4'd7: alu = {1'b0, rsv[15:1]};
      4'd8: alu = {rsv[7:0], rsv[15:8]};
      4'd9: alu = ~rsv;
      4'd13: alu = {15'd0, flag};
      default: alu = rdv;     // compare and parity leave rd alone
    endcase
  end

  wire out_bit = ir[8] ? rdv[15] : rdv[0];

  integer i;
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      active <= 1'b0; halted <= 1'b0; illegal <= 1'b0; late <= 1'b0;
      pc <= 0; link <= 0; flag <= 1'b0; s_done <= 1'b0;
      period <= 0; timer <= 0; due <= 1'b0;
      pin_out <= 0; pin_oe <= 0; pins_prev <= 0;
      for (i = 0; i < 4; i = i + 1) r[i] <= 0;
    end else if (!run) begin
      active <= 1'b0; halted <= 1'b0; illegal <= 1'b0; late <= 1'b0;
      pc <= 0; link <= 0; flag <= 1'b0; s_done <= 1'b0;
      period <= 0; timer <= 0; due <= 1'b0;
      pin_out <= 0; pin_oe <= 0; pins_prev <= pins;
      for (i = 0; i < 4; i = i + 1) r[i] <= 0;
    end else begin
      active    <= 1'b1;
      pins_prev <= pins;
      if (done) pc <= npc;

      if (tick) timer <= period;
      else if (timer != 16'd0) timer <= timer - 16'd1;
      due <= consume ? (due & tick) : avail;
      if (done) s_done <= 1'b0;
      else if (s_need & avail) s_done <= 1'b1;

      if (done & bad) begin
        halted  <= 1'b1;
        illegal <= 1'b1;
      end else if (done) begin
        case (op)
          OP_SYS: if (ir[8]) halted <= 1'b1;
          OP_PINS:
            for (i = 0; i < 4; i = i + 1)
              if (ir[4 + i]) begin
                if (ir[10]) pin_oe[{ir[9:8], i[1:0]}]  <= ir[i];
                else        pin_out[{ir[9:8], i[1:0]}] <= ir[i];
              end
          OP_OUT: begin
            r[rd] <= ir[8] ? {rdv[14:0], 1'b0} : {1'b0, rdv[15:1]};
            if (ir[7]) begin            // open drain: 0 drives low, 1 releases
              pin_out[pin] <= 1'b0;
              pin_oe[pin]  <= ~out_bit;
            end else begin
              pin_out[pin] <= out_bit;
              if (ir[6]) pin_out[pin ^ 4'd1] <= ~out_bit;
            end
          end
          OP_IN:   r[rd] <= ir[8] ? {rdv[14:0], pin_v} : {pin_v, rdv[15:1]};
          OP_WAIT: flag <= ~wait_match;
          OP_JMP: begin
            if (ir[10:8] == 3'd5) late <= 1'b0;
            if (ir[10:8] == 3'd6) link <= pc_inc;
          end
          OP_DJNZ: r[rd] <= rd_dec;
          OP_TST:  flag <= (pin_v == ir[10]);
          OP_LDI:  r[rd] <= ir[8] ? {ir[7:0], rdv[7:0]} : {8'd0, ir[7:0]};
          OP_ALU: begin
            r[rd] <= alu;
            case (ir[6:3])
              4'd10: flag <= (rdv == rsv);
              4'd11: flag <= (rdv < rsv);
              4'd12: flag <= ^rsv;
              default: ;
            endcase
          end
          OP_IMM:
            if (ir[8]) flag <= (rdv == {8'd0, ir[7:0]});
            else       r[rd] <= rdv + {{8{ir[7]}}, ir[7:0]};
          OP_FIFO: begin
            if (ir[6]) flag <= fifo_ok;
            if (rx_pop) r[rd] <= ir[7] ? {rx_data, 8'd0} : {8'd0, rx_data};
          end
          OP_TMR:
            case (ir[8:7])
              2'd0: period <= rdv;
              2'd1: begin timer <= rdv;    due <= 1'b0; end
              2'd2: begin timer <= period; due <= 1'b0; end
              2'd3: r[rd] <= timer;
            endcase
          default: ;
        endcase
      end

      // A deadline was missed: an S instruction arrived after its tick.
      // This comes last so that a new miss wins over JLATE clearing the flag.
      if (s_need & due) late <= 1'b1;
    end
  end

endmodule
