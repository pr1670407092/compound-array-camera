`timescale 1ns/1ps
// Per-Bayer-phase white-balance gain, 16x16 -> 32 with round-half-up and
// saturation. Two-stage pipeline keeps the pixel path at 1 px/clk.
module awb_gain (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        enable,
    input  wire        in_valid,
    input  wire [15:0] in_data,
    input  wire [9:0]  in_x,
    input  wire [8:0]  in_y,
    input  wire [15:0] gain_r_q12,
    input  wire [15:0] gain_b_q12,
    output reg         out_valid,
    output reg  [15:0] out_data,
    output reg  [9:0]  out_x,
    output reg  [8:0]  out_y
);
    wire [1:0] phase = {in_y[0], in_x[0]};
    reg [15:0] g_sel;
    always @* begin
        case (phase)
            2'd0: g_sel = gain_r_q12;
            2'd3: g_sel = gain_b_q12;
            default: g_sel = 16'h1000;
        endcase
    end

    reg        v1;
    reg [31:0] p1;
    reg [15:0] d1;
    reg [9:0]  x1;
    reg [8:0]  y1;
    wire [31:0] prod = in_data * g_sel;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            v1 <= 0; p1 <= 0; d1 <= 0; x1 <= 0; y1 <= 0;
            out_valid <= 0; out_data <= 0; out_x <= 0; out_y <= 0;
        end else begin
            v1 <= in_valid;
            p1 <= prod;
            d1 <= in_data;
            x1 <= in_x;
            y1 <= in_y;

            out_valid <= v1;
            out_x <= x1;
            out_y <= y1;
            if (!enable) begin
                out_data <= d1;
            end else if (((p1 + 32'd2048) >> 12) > 32'd65535) begin
                out_data <= 16'hFFFF;
            end else begin
                out_data <= (p1 + 32'd2048) >> 12;
            end
        end
    end
endmodule
