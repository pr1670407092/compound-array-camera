`timescale 1ns/1ps
// Stage 4b: 3x3 local-maximum detector on the matched-filter score.
// A candidate is emitted when the center is above THRESH and strictly
// greater than all eight neighbours.
module ds_nms3 #(
    parameter integer W = 480,
    parameter integer H = 224,
    parameter signed [26:0] THRESH = 27'sd450
)(
    input  wire               clk,
    input  wire               rst_n,
    input  wire               in_valid,
    input  wire signed [26:0] in_score,
    input  wire [8:0]         in_x,
    input  wire [7:0]         in_y,
    output reg                cand_valid,
    output reg  [8:0]         cand_x,
    output reg  [7:0]         cand_y,
    output reg  signed [26:0] cand_score,
    output reg                frame_done
);
    (* ram_style = "distributed" *) reg signed [26:0] lb0 [0:W-1];
    (* ram_style = "distributed" *) reg signed [26:0] lb1 [0:W-1];
    (* ram_style = "distributed" *) reg signed [26:0] lb2 [0:W-1];
    reg [1:0] wr;

    reg signed [26:0] p1_d1, p1_d2;
    reg signed [26:0] p2_d1, p2_d2;
    reg signed [26:0] cur_d1, cur_d2;

    reg signed [26:0] prev1, prev2;
    always @* begin
        case (wr)
            2'd0: begin prev1 = lb2[in_x]; prev2 = lb1[in_x]; end
            2'd1: begin prev1 = lb0[in_x]; prev2 = lb2[in_x]; end
            default: begin prev1 = lb1[in_x]; prev2 = lb0[in_x]; end
        endcase
    end

    wire signed [26:0] c00 = p2_d2;
    wire signed [26:0] c01 = p2_d1;
    wire signed [26:0] c02 = prev2;
    wire signed [26:0] c10 = p1_d2;
    wire signed [26:0] c11 = p1_d1;
    wire signed [26:0] c12 = prev1;
    wire signed [26:0] c20 = cur_d2;
    wire signed [26:0] c21 = cur_d1;
    wire signed [26:0] c22 = in_score;

    wire is_max = (c11 > THRESH) &&
                  (c11 > c00) && (c11 > c01) && (c11 > c02) &&
                  (c11 > c10) && (c11 > c12) &&
                  (c11 > c20) && (c11 > c21) && (c11 > c22);

    // Reset-free write port: three row buffers in distributed RAM.
    always @(posedge clk) begin
        if (in_valid) begin
            case (wr)
                2'd0: lb0[in_x] <= in_score;
                2'd1: lb1[in_x] <= in_score;
                default: lb2[in_x] <= in_score;
            endcase
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            wr <= 2'd0;
            p1_d1 <= 27'sd0; p1_d2 <= 27'sd0;
            p2_d1 <= 27'sd0; p2_d2 <= 27'sd0;
            cur_d1 <= 27'sd0; cur_d2 <= 27'sd0;
            cand_valid <= 1'b0; cand_x <= 9'd0; cand_y <= 8'd0;
            cand_score <= 27'sd0; frame_done <= 1'b0;
        end else begin
            cand_valid <= 1'b0;
            frame_done <= 1'b0;

            if (in_valid) begin
                if ((in_x == 9'd0) && (in_y == 8'd0))
                    wr <= 2'd0;
                else if (in_x == W - 1)
                    wr <= (wr == 2'd2) ? 2'd0 : wr + 1'b1;

                cur_d1 <= in_score;
                cur_d2 <= cur_d1;
                p1_d1 <= prev1;
                p1_d2 <= p1_d1;
                p2_d1 <= prev2;
                p2_d2 <= p2_d1;

                if ((in_x >= 9'd4) && (in_y >= 8'd4)) begin
                    cand_valid <= is_max;
                    cand_x <= in_x - 9'd3;
                    cand_y <= in_y - 8'd3;
                    cand_score <= c11;
                end
                if ((in_x == W - 1) && (in_y == H - 1))
                    frame_done <= 1'b1;
            end
        end
    end
endmodule
