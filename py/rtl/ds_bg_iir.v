`timescale 1ns/1ps
// Stage 3: causal IIR background at half resolution.
// P1 selection: bg_t = alpha*bg_(t-1) + (1-alpha)*frame_t, alpha=0.05.
// Fixed point: alpha = ALPHA_NUM / 2^ALPHA_SHIFT = 13/256 = 0.05078125.
// score = frame_t - bg_(t-1).
//
// Initialisation matches the parity baseline
// tools/downstream_parity.iir_warm8_float exactly: bg starts at zero, frames
// t=0..WARMUP_FRAMES-1 write the frame straight through, the IIR update still
// runs on frame t=WARMUP_FRAMES (the t=8 update), and the first score is
// emitted for frame t=FIRST_SCORE_FRAME (=9): score = f9 - bg_8.  Frames
// before FIRST_SCORE_FRAME emit neither a score nor out_valid, so the matched
// filter/CCL only ever see post-warm-up data (the offline parity table slices
// from t=9 for the same reason).
module ds_bg_iir #(
    parameter integer DW = 480,
    parameter integer DH = 224,
    parameter integer ALPHA_NUM = 13,
    parameter integer ALPHA_SHIFT = 8,
    parameter integer WARMUP_FRAMES = 8,
    parameter integer FIRST_SCORE_FRAME = 9
)(
    input  wire               clk,
    input  wire               rst_n,
    input  wire               in_valid,
    input  wire [15:0]        in_data,
    input  wire [8:0]         in_x,
    input  wire [7:0]         in_y,
    input  wire               frame_end,
    output reg                out_valid,
    output reg  signed [17:0] out_score,
    output reg  [8:0]         out_x,
    output reg  [7:0]         out_y
);
    localparam integer DEPTH = DW * DH;

    (* ram_style = "block" *) reg [15:0] bg_mem [0:DEPTH-1];

    reg [16:0] addr;
    reg [16:0] addr_s0, addr_s1;
    reg [15:0] din_s0, din_s1;
    reg [8:0]  x_s0, x_s1;
    reg [7:0]  y_s0, y_s1;
    reg        v_s0, v_s1;
    reg        fe_s0, fe_s1;
    reg [15:0] bg_q;
    reg [15:0] frame_count;

    wire signed [17:0] diff = $signed({1'b0, din_s1}) - $signed({1'b0, bg_q});
    // 13*diff needs 22 signed bits: |diff| <= 65535, 13*65535 = 851955.
    wire signed [21:0] diff_ext = {{4{diff[17]}}, diff};
    wire signed [21:0] diff_prod = diff_ext * ALPHA_NUM;
    wire signed [21:0] bg_adj = diff_prod >>> ALPHA_SHIFT;
    // alpha retention: bg_new = frame - alpha*(frame-bg)
    wire signed [22:0] bg_sum = $signed({7'b0, din_s1}) - bg_adj;
    wire [15:0] bg_new = (bg_sum < 0) ? 16'd0 :
                         (bg_sum > 23'sd65535) ? 16'hFFFF : bg_sum[15:0];
    wire warmup = (frame_count < WARMUP_FRAMES);
    wire score_en = (frame_count >= FIRST_SCORE_FRAME);

    // Stage 0: capture input and advance the linear half-res address.
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            addr <= 17'd0; addr_s0 <= 17'd0;
            din_s0 <= 16'd0; x_s0 <= 9'd0; y_s0 <= 8'd0;
            v_s0 <= 1'b0; fe_s0 <= 1'b0;
        end else begin
            v_s0 <= in_valid;
            fe_s0 <= frame_end;
            if (in_valid) begin
                if ((in_x == 9'd0) && (in_y == 8'd0))
                    addr <= 17'd0;
                else
                    addr <= addr + 1'b1;
                din_s0 <= in_data;
                x_s0 <= in_x;
                y_s0 <= in_y;
            end
            addr_s0 <= addr;
        end
    end

    // Stage 1: synchronous BRAM read.
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            bg_q <= 16'd0; addr_s1 <= 17'd0;
            din_s1 <= 16'd0; x_s1 <= 9'd0; y_s1 <= 8'd0;
            v_s1 <= 1'b0; fe_s1 <= 1'b0;
        end else begin
            if (v_s0) bg_q <= bg_mem[addr_s0];
            addr_s1 <= addr_s0;
            din_s1 <= din_s0; x_s1 <= x_s0; y_s1 <= y_s0;
            v_s1 <= v_s0; fe_s1 <= fe_s0;
        end
    end

    // Reset-free write port: simple dual-port BRAM (read in stage 1).
    always @(posedge clk) begin
        if (v_s1)
            bg_mem[addr_s1] <= warmup ? din_s1 : bg_new;
    end

    // Stage 2: IIR update, score output.
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            out_valid <= 1'b0; out_score <= 18'sd0;
            out_x <= 9'd0; out_y <= 8'd0;
            frame_count <= 16'd0;
        end else begin
            out_valid <= 1'b0;
            if (v_s1) begin
                // Valid-score gate: frames < FIRST_SCORE_FRAME keep updating
                // the background (including the t=8 IIR update) but emit no
                // data downstream, matching iir_warm8_float's t>=9 output.
                if (score_en) begin
                    out_score <= diff;
                    out_valid <= 1'b1;
                end else begin
                    out_score <= 18'sd0;
                end
                out_x <= x_s1;
                out_y <= y_s1;
            end
            // Saturate so a long run can never wrap back into warm-up.
            if (v_s1 && fe_s1 && (frame_count != 16'hFFFF))
                frame_count <= frame_count + 1'b1;
        end
    end
endmodule
