`timescale 1ns/1ps
module sim_exposure (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        in_valid,
    input  wire [15:0] in_data,
    input  wire        in_sof,
    input  wire        in_eol,
    input  wire [15:0] gain_q12,
    output reg         out_valid,
    output reg  [15:0] out_data,
    output reg         out_sof,
    output reg         out_eol
);
    reg [47:0] prod;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            out_valid <= 0; out_data <= 0; out_sof <= 0; out_eol <= 0;
        end else begin
            out_valid <= in_valid;
            out_sof <= in_sof;
            out_eol <= in_eol;
            prod = in_data * gain_q12;
            prod = (prod + 48'd2048) >> 12;
            if (prod > 48'd65535)
                out_data <= 16'hFFFF;
            else
                out_data <= prod[15:0];
        end
    end
endmodule
