`timescale 1ns/1ps
// Small pixel FIFO for the TAP1 statistics side path.
// Payload: data16 + x10 + y9 + sof + eol = 37 bits.
module stats_fifo #(
    parameter integer DEPTH = 64
)(
    input  wire        clk,
    input  wire        rst_n,
    input  wire        wr_en,
    input  wire [15:0] din_data,
    input  wire [9:0]  din_x,
    input  wire [8:0]  din_y,
    input  wire        din_sof,
    input  wire        din_eol,
    input  wire        rd_en,
    output wire [15:0] dout_data,
    output wire [9:0]  dout_x,
    output wire [8:0]  dout_y,
    output wire        dout_sof,
    output wire        dout_eol,
    output wire        empty,
    output wire        ready,
    output wire        full
);
    reg [36:0] mem [0:DEPTH-1];
    integer i;
    initial for (i = 0; i < DEPTH; i = i + 1) mem[i] = 37'd0;
    reg [6:0]  wptr, rptr;
    reg [6:0]  count;

    assign empty = (count == 0);
    assign full  = (count == DEPTH);
    assign ready = (count < DEPTH - 8);
    assign dout_data = mem[rptr][36:21];
    assign dout_x    = mem[rptr][20:11];
    assign dout_y    = mem[rptr][10:2];
    assign dout_sof  = mem[rptr][1];
    assign dout_eol  = mem[rptr][0];

    always @(posedge clk) begin
        if (wr_en && !full)
            mem[wptr] <= {din_data, din_x, din_y, din_sof, din_eol};
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            wptr <= 0; rptr <= 0;
        end else begin
            if (wr_en && !full)
                wptr <= (wptr == DEPTH - 1) ? 7'd0 : wptr + 1;
            if (rd_en && !empty)
                rptr <= (rptr == DEPTH - 1) ? 7'd0 : rptr + 1;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            count <= 0;
        end else begin
            case ({wr_en && !full, rd_en && !empty})
                2'b10: count <= count + 1;
                2'b01: count <= count - 1;
                default: count <= count;
            endcase
        end
    end
endmodule
