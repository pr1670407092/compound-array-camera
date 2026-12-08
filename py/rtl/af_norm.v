`timescale 1ns/1ps
// log-domain FV normalization: log2(sum_fv) - 2*log2(sum_y) + log2(count).
module af_norm #(
    parameter LOG_LUT = "log2_lut.mem"
)(
    input  wire [55:0] sum_fv,
    input  wire [39:0] sum_y,
    input  wire [23:0] count,
    input  wire        valid,
    output reg  signed [19:0] fv_log
);
    wire signed [19:0] lf, ly, lc;
    log2_u64 #(.LUT_FILE(LOG_LUT)) u_f (.x({8'd0, sum_fv}), .y(lf));
    log2_u64 #(.LUT_FILE(LOG_LUT)) u_y (.x({24'd0, sum_y}), .y(ly));
    log2_u64 #(.LUT_FILE(LOG_LUT)) u_c (.x({40'd0, count}), .y(lc));

    always @* begin
        if ((sum_y != 0) && (count != 0))
            fv_log = lf - (ly << 1) + lc;
        else
            fv_log = -20'sd32768;
    end
endmodule
