`timescale 1ns/1ps
// AE controller v2: mode 1 log-P, mode 2 log-PI, mode 3 p50+highlight PI.
// One update per frame; all math is multi-cycle in the vertical blank.
module ae_ctrl_v2 #(
    parameter LOG_LUT = "log2_lut.mem",
    parameter EXP_LUT = "exp2_lut.mem"
)(
    input  wire        clk,
    input  wire        rst_n,
    input  wire        start,
    input  wire        enable,
    input  wire [1:0]  mode,          // 1 P, 2 PI, 3 percentile PI
    input  wire [15:0] target,        // Q0.16, normally 0x7333
    input  wire [39:0] sum,
    input  wire [23:0] count,
    input  wire [15:0] p50_q16,
    input  wire [15:0] p99_q16,
    input  wire [23:0] clip_cnt,
    output reg  [15:0] gain_q12,
    output reg         done,
    output reg         converged
);
    localparam signed [19:0] TARGET_LOG = -20'sd295;  // log2(0.45) in Q8.8

    reg [2:0] state;
    reg signed [19:0] ls, lc, log_meter, err;
    reg signed [19:0] integral;
    reg signed [19:0] delta_r;
    reg [15:0] gain_r;
    reg [2:0]  conv_cnt;

    reg [63:0] log_in;
    wire signed [19:0] log_out;
    wire [31:0] exp_out;
    wire signed [19:0] exp_in = delta_r;

    log2_u64 #(.LUT_FILE(LOG_LUT)) u_log (.x(log_in), .y(log_out));
    exp2_q16 #(.LUT_FILE(EXP_LUT)) u_exp (.x(exp_in), .y(exp_out));

    always @* begin
        case (state)
            3'd1: log_in = (mode == 2'd3) ? {48'd0, p50_q16} : {24'd0, sum};
            3'd2: log_in = {40'd0, count};
            default: log_in = 64'd1;
        endcase
    end

    function signed [19:0] abs20;
        input signed [19:0] v;
        begin
            abs20 = v[19] ? -v : v;
        end
    endfunction

    reg signed [19:0] d;
    reg signed [19:0] integ_next;
    reg [47:0] prod;
    reg [15:0] gnext;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state <= 0; ls <= 0; lc <= 0; log_meter <= 0; err <= 0;
            integral <= 0; delta_r <= 0; gain_r <= 16'h1000; conv_cnt <= 0;
            gain_q12 <= 16'h1000; done <= 0; converged <= 0;
        end else begin
            done <= 0;
            case (state)
                3'd0: begin
                    if (start) begin
                        err <= 0;
                        if (mode == 2'd0) begin
                            done <= 1;
                            state <= 0;
                        end else begin
                            state <= 1;
                        end
                    end
                end
                3'd1: begin
                    if (mode == 2'd3) begin
                        log_meter <= log_out - 20'sd4096;  // p50 Q16.16 -> Q0.16
                        state <= 3;
                    end else begin
                        ls <= log_out;
                        state <= 2;
                    end
                end
                3'd2: begin
                    lc <= log_out;
                    log_meter <= ls - log_out - 20'sd4096;  // DN mean -> Q0.16
                    state <= 3;
                end
                3'd3: begin
                    err <= TARGET_LOG - log_meter;
                    state <= 4;
                end
                3'd4: begin
                    d = (err >>> 1);  // Kp = 0.5
                    if (mode != 2'd1) begin
                        if (abs20(err) > 20'sd256) integral <= 0;
                        else if ((abs20(err) > 20'sd8) && (abs20(err) <= 20'sd128)) begin
                            integ_next = integral + ((err * 20'sd20) >>> 8);
                            if (integ_next > 20'sd102) integ_next = 20'sd102;
                            if (integ_next < -20'sd102) integ_next = -20'sd102;
                            integral <= integ_next;
                        end
                        d = d + integral;
                    end
                    if ((p99_q16 > 16'd62000) || (clip_cnt * 24'd100 > count))
                        d = d - 20'sd38;  // 0.15 EV highlight guard
                    if (d > 20'sd82) d = 20'sd82;
                    if (d < -20'sd82) d = -20'sd82;
                    delta_r <= d;
                    state <= 5;
                end
                3'd5: begin
                    prod = gain_r * exp_out;
                    gnext = prod[31:16];
                    if (gnext < 16'h0400) gnext = 16'h0400;
                    if (gnext > 16'h8000) gnext = 16'h8000;
                    if (enable) gain_r <= gnext;
                    else gain_r <= 16'h1000;
                    gain_q12 <= enable ? gnext : 16'h1000;
                    if (abs20(err) < 20'sd8) begin
                        if (conv_cnt != 3'd7) conv_cnt <= conv_cnt + 1;
                    end else conv_cnt <= 0;
                    converged <= (conv_cnt >= 3'd5);
                    done <= 1;
                    state <= 0;
                end
                default: state <= 0;
            endcase
        end
    end
endmodule
