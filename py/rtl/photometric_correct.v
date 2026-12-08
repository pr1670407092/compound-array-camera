`timescale 1ns/1ps
// Per-lane photometric alignment: y = clamp(((x * gain_q12) + offset*4096) >> 12)
module photometric_correct #(
    parameter integer W = 512,
    parameter integer GAIN_Q12 = 4096,
    parameter integer OFFSET = 0
)(
    input  wire        clk,
    input  wire        rst_n,
    input  wire        in_valid,
    input  wire [15:0] in_data,
    input  wire [9:0]  in_x,
    input  wire [8:0]  in_y,
    output reg         out_valid,
    output reg  [15:0] out_data,
    output reg  [9:0]  out_x,
    output reg  [8:0]  out_y
);
    localparam signed [31:0] MAXQ = 32'sd65535 * 32'sd4096;
    reg signed [31:0] prod;
    reg signed [31:0] sum;
    reg signed [31:0] rnd;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            out_valid <= 0; out_data <= 0; out_x <= 0; out_y <= 0;
            prod <= 0; sum <= 0; rnd <= 0;
        end else begin
            out_valid <= in_valid;
            out_x <= in_x;
            out_y <= in_y;
            prod = $signed({1'b0, in_data}) * GAIN_Q12;
            sum  = prod + (OFFSET * 32'sd4096);
            rnd  = sum + 32'sd2048;
            if (rnd < 0)
                out_data <= 16'd0;
            else if (rnd > MAXQ)
                out_data <= 16'hFFFF;
            else
                out_data <= rnd[27:12];
        end
    end
endmodule
