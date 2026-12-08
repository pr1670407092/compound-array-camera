`timescale 1ns/1ps
// Stage 4a: 5x5 zero-mean matched filter on the half-res score map.
// Q6 approximation of the resolution-scaled Gaussian (sigma=0.5), zero mean:
//   centre 56, axial 5, diagonal -3, all remaining taps -4 (sum 0).
// Equivalent integer form:
//   K = -4*sum25 + 60*centre + 9*plus4 + diag4.
// The output is scaled by 2^-6, so the noise gain is 0.928 (L2 norm 59.4/64).
// THRESH must be recalibrated: the exact 5x5 float thresholds 155..458 LSB on
// the four parity backgrounds map to about 144..425 LSB for this Q6 kernel.
module ds_matched5 #(
    parameter integer W = 480,
    parameter integer H = 224
)(
    input  wire               clk,
    input  wire               rst_n,
    input  wire               in_valid,
    input  wire signed [17:0] in_score,
    input  wire [8:0]         in_x,
    input  wire [7:0]         in_y,
    output reg                out_valid,
    output reg  signed [26:0] out_score,
    output reg  [8:0]         out_x,
    output reg  [7:0]         out_y
);
    // Current-row history: x-1 .. x-4.
    reg signed [17:0] h0, h1, h2, h3;

    // Five raw-pixel row buffers: current row plus the previous four.
    (* ram_style = "distributed" *) reg signed [17:0] lb0 [0:W-1];
    (* ram_style = "distributed" *) reg signed [17:0] lb1 [0:W-1];
    (* ram_style = "distributed" *) reg signed [17:0] lb2 [0:W-1];
    (* ram_style = "distributed" *) reg signed [17:0] lb3 [0:W-1];
    (* ram_style = "distributed" *) reg signed [17:0] lb4 [0:W-1];
    reg [2:0] wr_row;

    // y-1 .. y-4 at the current x, selected from the four oldest banks.
    reg signed [17:0] r1, r2, r3, r4;
    always @* begin
        case (wr_row)
            3'd0: begin r1 = lb4[in_x]; r2 = lb3[in_x]; r3 = lb2[in_x]; r4 = lb1[in_x]; end
            3'd1: begin r1 = lb0[in_x]; r2 = lb4[in_x]; r3 = lb3[in_x]; r4 = lb2[in_x]; end
            3'd2: begin r1 = lb1[in_x]; r2 = lb0[in_x]; r3 = lb4[in_x]; r4 = lb3[in_x]; end
            3'd3: begin r1 = lb2[in_x]; r2 = lb1[in_x]; r3 = lb0[in_x]; r4 = lb4[in_x]; end
            default: begin r1 = lb3[in_x]; r2 = lb2[in_x]; r3 = lb1[in_x]; r4 = lb0[in_x]; end
        endcase
    end

    // Four-deep column history for each stored row: d1=x-1 .. d4=x-4.
    reg signed [17:0] r1d1, r1d2, r1d3, r1d4;
    reg signed [17:0] r2d1, r2d2, r2d3, r2d4;
    reg signed [17:0] r3d1, r3d2, r3d3, r3d4;
    reg signed [17:0] r4d1, r4d2, r4d3, r4d4;

    // Row sums over the five columns x-4..x (21-bit signed).
    wire signed [20:0] s0 = r4d4 + r4d3 + r4d2 + r4d1 + r4;
    wire signed [20:0] s1 = r3d4 + r3d3 + r3d2 + r3d1 + r3;
    wire signed [20:0] s2 = r2d4 + r2d3 + r2d2 + r2d1 + r2;
    wire signed [20:0] s3 = r1d4 + r1d3 + r1d2 + r1d1 + r1;
    wire signed [20:0] s4 = h3 + h2 + h1 + h0 + in_score;

    wire signed [22:0] all25 = s0 + s1 + s2 + s3 + s4;
    wire signed [17:0] centre = r2d2;
    wire signed [20:0] plus4 = r2d3 + r2d1 + r3d2 + r1d2;
    wire signed [20:0] diag4 = r3d3 + r3d1 + r1d3 + r1d1;

    wire signed [26:0] centre_ext = {{9{centre[17]}}, centre};
    wire signed [26:0] plus_ext   = {{6{plus4[20]}}, plus4};
    wire signed [26:0] diag_ext   = {{6{diag4[20]}}, diag4};
    wire signed [26:0] all_ext    = {{4{all25[22]}}, all25};
    wire signed [26:0] ksum = (centre_ext <<< 6) - (centre_ext <<< 2)
                            + (plus_ext <<< 3) + plus_ext
                            + diag_ext
                            - (all_ext <<< 2);

    wire h_valid = in_valid && (in_x >= 9'd4);
    wire v_valid = h_valid && (in_y >= 8'd4);

    // S4-MF-BORDER decision (2026-12-07): the 2-pixel dead border is RETAINED.
    // Valid centres are [2, W-3] x [2, H-3] in the matched-filter input
    // coordinate frame (this causal raster emits the centre (x-2,y-2) for the
    // window ending at x,y).  A scipy-reflect border would need two extra tail
    // columns per row plus two tail rows and a CCL raster change (a causal
    // symmetric 5x5 can only emit W centres in W beats), so the downstream
    // parity gate explicitly compares the interior FOV instead
    // (tools/downstream_parity.py, 2,800/107,520 = 2.60% of a 480x224 frame).
    // Do not "fix" this without reworking the raster and recalibrating THRESH.

    // All columns are stored because the non-separable 5x5 window needs x-4..x
    // from each previous row; only the output is blanked for x<4 / y<4.
    always @(posedge clk) begin
        if (in_valid) begin
            case (wr_row)
                3'd0: lb0[in_x] <= in_score;
                3'd1: lb1[in_x] <= in_score;
                3'd2: lb2[in_x] <= in_score;
                3'd3: lb3[in_x] <= in_score;
                default: lb4[in_x] <= in_score;
            endcase
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            h0 <= 18'sd0; h1 <= 18'sd0; h2 <= 18'sd0; h3 <= 18'sd0;
            r1d1 <= 18'sd0; r1d2 <= 18'sd0; r1d3 <= 18'sd0; r1d4 <= 18'sd0;
            r2d1 <= 18'sd0; r2d2 <= 18'sd0; r2d3 <= 18'sd0; r2d4 <= 18'sd0;
            r3d1 <= 18'sd0; r3d2 <= 18'sd0; r3d3 <= 18'sd0; r3d4 <= 18'sd0;
            r4d1 <= 18'sd0; r4d2 <= 18'sd0; r4d3 <= 18'sd0; r4d4 <= 18'sd0;
            wr_row <= 3'd0;
            out_valid <= 1'b0; out_score <= 27'sd0;
            out_x <= 9'd0; out_y <= 8'd0;
        end else begin
            out_valid <= 1'b0;
            if (in_valid) begin
                h3 <= h2; h2 <= h1; h1 <= h0; h0 <= in_score;
                r1d4 <= r1d3; r1d3 <= r1d2; r1d2 <= r1d1; r1d1 <= r1;
                r2d4 <= r2d3; r2d3 <= r2d2; r2d2 <= r2d1; r2d1 <= r2;
                r3d4 <= r3d3; r3d3 <= r3d2; r3d2 <= r3d1; r3d1 <= r3;
                r4d4 <= r4d3; r4d3 <= r4d2; r4d2 <= r4d1; r4d1 <= r4;
                if ((in_x == 9'd0) && (in_y == 8'd0))
                    wr_row <= 3'd0;
                else if (in_x == W - 1)
                    wr_row <= (wr_row == 3'd4) ? 3'd0 : wr_row + 1'b1;
            end
            // Keep a full-raster stream: border pixels carry score 0 so
            // downstream CCL and NMS keep a simple row schedule.
            if (in_valid) begin
                out_valid <= 1'b1;
                out_score <= v_valid ? (ksum >>> 6) : 27'sd0;
                out_x <= in_x;
                out_y <= in_y;
            end
        end
    end
endmodule
