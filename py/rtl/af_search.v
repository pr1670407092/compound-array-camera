`timescale 1ns/1ps
// Focus search: mode 0 = full 9-level scan, mode 1 = coarse 3+2.
// The output pos selects the focus-stack frame; best_pos is the result.
module af_search (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        start,
    input  wire        mode,          // 0 full, 1 coarse 3+2
    input  wire        fv_valid,
    input  wire signed [19:0] fv_log,
    output reg  [3:0]  pos,
    output reg  [3:0]  best_pos,
    output reg  [2:0]  state,
    output reg  [3:0]  steps,
    output reg         done,
    output reg         fail
);
    reg signed [19:0] fv [0:8];
    reg        seen [0:8];
    reg [3:0]  step;
    reg [3:0]  base;
    integer i;
    reg signed [19:0] best;
    reg [3:0] best_i;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state <= 0; pos <= 0; best_pos <= 0; steps <= 0; done <= 0; fail <= 0; step <= 0; base <= 0;
            for (i = 0; i < 9; i = i + 1) begin fv[i] <= 0; seen[i] <= 0; end
        end else begin
            done <= 0;
            case (state)
                3'd0: begin
                    if (start) begin
                        for (i = 0; i < 9; i = i + 1) seen[i] <= 0;
                        step <= 0; steps <= 0; pos <= 0; fail <= 0;
                        state <= 1;
                    end
                end
                3'd1: begin
                    if (fv_valid) begin
                        fv[pos] <= fv_log;
                        seen[pos] <= 1;
                        steps <= steps + 1;
                        if (!mode) begin
                            if (pos == 4'd8) state <= 2;
                            else pos <= pos + 1;
                        end else begin
                            case (step)
                                4'd0: begin pos <= 4'd4; step <= 1; end
                                4'd1: begin pos <= 4'd8; step <= 2; end
                                4'd2: begin
                                    // coarse winner among 0/4/8; fv[8] is being
                                    // written this cycle, so use fv_log for pos 8
                                    best = fv[0]; best_i = 0;
                                    if (fv[4] > best) begin best = fv[4]; best_i = 4; end
                                    if (fv_log > best) begin best = fv_log; best_i = pos; end
                                    base <= best_i[3:0];
                                    if (best_i == 0) pos <= 4'd1;
                                    else pos <= best_i - 1;
                                    step <= 3;
                                end
                                4'd3: begin
                                    if (base < 4'd8) pos <= base + 1;
                                    else pos <= base - 1;
                                    step <= 4;
                                end
                                default: state <= 2;
                            endcase
                        end
                    end
                end
                3'd2: begin
                    best = -20'sd32768; best_i = 0;
                    for (i = 0; i < 9; i = i + 1) begin
                        if (seen[i] && (fv[i] > best)) begin best = fv[i]; best_i = i[3:0]; end
                    end
                    best_pos <= best_i;
                    fail <= (best == -20'sd32768);
                    done <= 1;
                    state <= 0;
                end
                default: state <= 0;
            endcase
        end
    end
endmodule
