`timescale 1ns/1ps
// AWB decision: GW (method=0) or Shades-of-Gray p=6 (method=1).
// Gains are Q4.12, G is fixed at 1.0; deadband/slew/IIR run at frame rate.
module awb_ctrl #(
    parameter LOG_LUT = "log2_lut.mem",
    parameter EXP_LUT = "exp2_lut.mem"
)(
    input  wire        clk,
    input  wire        rst_n,
    input  wire        start,
    input  wire [1:0]  method,       // 0 GW, 1 SoG p=6, 2 WP-P99
    input  wire        enable,
    input  wire [39:0] sum_r, sum_gr, sum_gb, sum_b,
    input  wire [23:0] cnt_r, cnt_gr, cnt_gb, cnt_b,
    input  wire [63:0] sog_sum_r, sog_sum_gr, sog_sum_gb, sog_sum_b,
    input  wire [23:0] sog_cnt_r, sog_cnt_gr, sog_cnt_gb, sog_cnt_b,
    input  wire [15:0] wp_r, wp_gr, wp_gb, wp_b,
    output reg  [15:0] gain_r_q12,
    output reg  [15:0] gain_b_q12,
    output reg         zero_eff,     // stats had a zero row/phase (level)
    output reg         done
);
    reg [2:0] state;
    reg [2:0] idx;
    reg signed [19:0] lsum [0:3];
    reg signed [19:0] lcnt [0:3];
    reg signed [23:0] lm [0:3];
    reg signed [23:0] dr, db;
    reg signed [23:0] target_r, target_b;
    reg [15:0] prev_r, prev_b;
    reg [15:0] next_r, next_b;

    reg [63:0] log_in;
    wire signed [19:0] log_out;
    wire signed [19:0] exp_r_in = dr[19:0];
    wire signed [19:0] exp_b_in = db[19:0];
    wire [31:0] exp_r_out, exp_b_out;

    log2_u64 #(.LUT_FILE(LOG_LUT)) u_log (.x(log_in), .y(log_out));
    exp2_q16 #(.LUT_FILE(EXP_LUT)) u_expr (.x(exp_r_in), .y(exp_r_out));
    exp2_q16 #(.LUT_FILE(EXP_LUT)) u_expb (.x(exp_b_in), .y(exp_b_out));

    always @* begin
        case (idx)
            3'd0: log_in = (method == 2'd1) ? sog_sum_r : ((method == 2'd2) ? {48'd0, wp_r} : {24'd0, sum_r});
            3'd1: log_in = (method == 2'd1) ? sog_sum_gr : ((method == 2'd2) ? {48'd0, wp_gr} : {24'd0, sum_gr});
            3'd2: log_in = (method == 2'd1) ? sog_sum_gb : ((method == 2'd2) ? {48'd0, wp_gb} : {24'd0, sum_gb});
            3'd3: log_in = (method == 2'd1) ? sog_sum_b : ((method == 2'd2) ? {48'd0, wp_b} : {24'd0, sum_b});
            3'd4: log_in = (method == 2'd1) ? {40'd0, sog_cnt_r} : {40'd0, cnt_r};
            3'd5: log_in = (method == 2'd1) ? {40'd0, sog_cnt_gr} : {40'd0, cnt_gr};
            3'd6: log_in = (method == 2'd1) ? {40'd0, sog_cnt_gb} : {40'd0, cnt_gb};
            default: log_in = (method == 2'd1) ? {40'd0, sog_cnt_b} : {40'd0, cnt_b};
        endcase
    end

    function [15:0] clamp_gain;
        input [31:0] g;
        begin
            if (g < 32'd1024) clamp_gain = 16'd1024;        // 0.25
            else if (g > 32'd16384) clamp_gain = 16'd16384; // 4.0
            else clamp_gain = g[15:0];
        end
    endfunction

    integer p;
    reg [15:0] tgt;
    wire stats_ok =
        (method == 2'd0) ? ((cnt_r != 0) && (cnt_gr != 0) && (cnt_gb != 0) && (cnt_b != 0)) :
        (method == 2'd1) ? ((sog_cnt_r != 0) && (sog_cnt_gr != 0) && (sog_cnt_gb != 0) && (sog_cnt_b != 0)) :
                           ((wp_r != 0) && (wp_gr != 0) && (wp_gb != 0) && (wp_b != 0));

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state <= 0; idx <= 0; done <= 0; zero_eff <= 0;
            prev_r <= 16'h1000; prev_b <= 16'h1000;
            gain_r_q12 <= 16'h1000; gain_b_q12 <= 16'h1000;
            next_r <= 16'h1000; next_b <= 16'h1000;
            dr <= 0; db <= 0; target_r <= 0; target_b <= 0;
            for (p = 0; p < 4; p = p + 1) begin lsum[p] <= 0; lcnt[p] <= 0; lm[p] <= 0; end
        end else begin
            done <= 0;
            case (state)
                3'd0: begin
                    if (start) begin
                        idx <= 0;
                        state <= 1;
                    end
                end
                3'd1: begin
                    if (method == 2'd2) begin
                        lsum[idx[1:0]] <= log_out;
                        if (idx == 3'd3) state <= 2;
                        else idx <= idx + 1;
                    end else begin
                        if (idx < 4) lsum[idx[1:0]] <= log_out;
                        else         lcnt[idx[1:0]] <= log_out;
                        if (idx == 3'd7) state <= 2;
                        else idx <= idx + 1;
                    end
                end
                3'd2: begin
                    for (p = 0; p < 4; p = p + 1) begin
                        if (method == 2'd2)
                            lm[p] <= lsum[p];
                        else if (method == 2'd1)
                            lm[p] <= ((lsum[p] - lcnt[p]) * 32'sd10923) >>> 16;  // 1/6 Q16
                        else
                            lm[p] <= lsum[p] - lcnt[p];
                    end
                    state <= 3;
                end
                3'd3: begin
                    dr <= ((lm[1] + lm[2]) >>> 1) - lm[0];
                    db <= ((lm[1] + lm[2]) >>> 1) - lm[3];
                    state <= 4;
                end
                3'd4: begin
                    target_r <= clamp_gain(exp_r_out >>> 4);
                    target_b <= clamp_gain(exp_b_out >>> 4);
                    state <= 5;
                end
                3'd5: begin
                    if (!enable) begin
                        next_r = 16'h1000;
                        next_b = 16'h1000;
                    end else if (!stats_ok) begin
                        // Zero-effective stats: hold previous frame gain, raise monitor.
                        next_r = prev_r;
                        next_b = prev_b;
                        zero_eff <= 1;
                    end else begin
                        zero_eff <= 0;
                        next_r = prev_r + (($signed({8'd0, target_r[15:0]}) - $signed({8'd0, prev_r})) >>> 3);
                        next_b = prev_b + (($signed({8'd0, target_b[15:0]}) - $signed({8'd0, prev_b})) >>> 3);
                        if (next_r > prev_r + (prev_r >> 3)) next_r = prev_r + (prev_r >> 3);
                        if (next_r < prev_r - (prev_r >> 3)) next_r = prev_r - (prev_r >> 3);
                        if (next_b > prev_b + (prev_b >> 3)) next_b = prev_b + (prev_b >> 3);
                        if (next_b < prev_b - (prev_b >> 3)) next_b = prev_b - (prev_b >> 3);
                        if ((target_r[15:0] > prev_r - (prev_r >> 7)) && (target_r[15:0] < prev_r + (prev_r >> 7))) next_r = prev_r;
                        if ((target_b[15:0] > prev_b - (prev_b >> 7)) && (target_b[15:0] < prev_b + (prev_b >> 7))) next_b = prev_b;
                    end
                    prev_r <= next_r;
                    prev_b <= next_b;
                    gain_r_q12 <= next_r;
                    gain_b_q12 <= next_b;
                    done <= 1;
                    state <= 0;
                end
                default: state <= 0;
            endcase
        end
    end
endmodule
