`timescale 1ns/1ps
// 4-lane 2x2 frame-replay: two validated 2-lane total-map tops plus the
// vertical hard stitch used by quad_top.  This is a reduced-rate parity
// demo (full-frame ROM replay), not a streaming front end.
//
// Each inner top emits 960x256; row 255 lies outside the 960x448 canvas
// (the vertical overlap is rows 193..254), so it is gated before the
// vertical stitch, whose HTOP is 255.
module quad_totalmap_top #(
    parameter integer W = 512,
    parameter integer H = 256,
    parameter integer NX = 33,
    parameter integer NY = NX,
    parameter integer SHIFT_X = $clog2(W / (NX - 1)),
    parameter integer SHIFT_Y = $clog2(H / (NY - 1)),
    parameter integer XW = $clog2(W) + 1,
    parameter integer YW = $clog2(H) + 1,
    parameter integer AW = $clog2(W * H) + 1,
    parameter integer NW = $clog2(NX * NY),
    parameter integer OVERLAP = 64,
    parameter integer VOVER = 62,
    parameter integer OXW = $clog2(2 * W - OVERLAP),
    parameter integer OYW = $clog2(2 * (H - 1) - VOVER),
    parameter TL_FILE = "G:/python-G/phd/photo/py/data/stage3/laneL.mem",
    parameter TR_FILE = "G:/python-G/phd/photo/py/data/stage3/laneR.mem",
    parameter BL_FILE = "G:/python-G/phd/photo/py/data/stage3/laneBL.mem",
    parameter BR_FILE = "G:/python-G/phd/photo/py/data/stage3/laneBR.mem",
    parameter TL_SX_FILE = "G:/python-G/phd/photo/py/data/stage3/mb_l_sx.mem",
    parameter TL_SY_FILE = "G:/python-G/phd/photo/py/data/stage3/mb_l_sy.mem",
    parameter TR_SX_FILE = "G:/python-G/phd/photo/py/data/stage3/mb_r_sx.mem",
    parameter TR_SY_FILE = "G:/python-G/phd/photo/py/data/stage3/mb_r_sy.mem",
    parameter BL_SX_FILE = "G:/python-G/phd/photo/py/data/stage3/mb_bl_sx.mem",
    parameter BL_SY_FILE = "G:/python-G/phd/photo/py/data/stage3/mb_bl_sy.mem",
    parameter BR_SX_FILE = "G:/python-G/phd/photo/py/data/stage3/mb_br_sx.mem",
    parameter BR_SY_FILE = "G:/python-G/phd/photo/py/data/stage3/mb_br_sy.mem",
    parameter WGT_FILE = "G:/python-G/phd/photo/py/data/stage3/feather_w.mem",
    parameter W0_FILE = "G:/python-G/phd/photo/py/data/stage3/mb_w0.mem",
    parameter W1_FILE = "G:/python-G/phd/photo/py/data/stage3/mb_w1.mem",
    parameter W2_FILE = "G:/python-G/phd/photo/py/data/stage3/mb_w2.mem",
    parameter W3_FILE = "G:/python-G/phd/photo/py/data/stage3/mb_w3.mem"
)(
    input  wire        clk,
    input  wire        rst_n,
    input  wire        start,
    output wire        out_valid,
    output wire [15:0] out_data,
    output wire [OXW-1:0] out_x,
    output wire [OYW-1:0] out_y,
    output wire        frame_end
);
    wire        t_valid, b_valid;
    wire [15:0] t_data, b_data;
    wire [OXW-1:0] t_x, b_x;
    wire [YW-1:0] t_y, b_y;

    reg  top_start, bot_start;
    reg  run, bot_started;

    // Bottom pair starts after the top overlap is available.  The inner top
    // serializes each 960-wide row, so its output row 195 appears about one
    // row time after warp row 195; the top buffer row for VSTART=193 has
    // already been written by then.
    wire top_row195 = t_valid && (t_y == (H + 1 - VOVER)) && (t_x == 0);
    wire top_gated  = t_valid && (t_y != (H - 1));
    wire bot_gated  = b_valid && (b_y != (H - 1));

    hires_totalmap_top #(
        .W(W), .H(H), .NX(NX), .NY(NY),
        .SHIFT_X(SHIFT_X), .SHIFT_Y(SHIFT_Y),
        .XW(XW), .YW(YW), .AW(AW), .NW(NW),
        .OVERLAP(OVERLAP), .OXW(OXW),
        .L_FILE(TL_FILE), .R_FILE(TR_FILE), .WGT_FILE(WGT_FILE),
        .L_SX_FILE(TL_SX_FILE), .L_SY_FILE(TL_SY_FILE),
        .R_SX_FILE(TR_SX_FILE), .R_SY_FILE(TR_SY_FILE),
        .W0_FILE(W0_FILE), .W1_FILE(W1_FILE),
        .W2_FILE(W2_FILE), .W3_FILE(W3_FILE)
    ) u_top (
        .clk(clk), .rst_n(rst_n), .start(top_start),
        .out_valid(t_valid), .out_data(t_data),
        .out_x(t_x), .out_y(t_y), .frame_end()
    );

    hires_totalmap_top #(
        .W(W), .H(H), .NX(NX), .NY(NY),
        .SHIFT_X(SHIFT_X), .SHIFT_Y(SHIFT_Y),
        .XW(XW), .YW(YW), .AW(AW), .NW(NW),
        .OVERLAP(OVERLAP), .OXW(OXW),
        .L_FILE(BL_FILE), .R_FILE(BR_FILE), .WGT_FILE(WGT_FILE),
        .L_SX_FILE(BL_SX_FILE), .L_SY_FILE(BL_SY_FILE),
        .R_SX_FILE(BR_SX_FILE), .R_SY_FILE(BR_SY_FILE),
        .W0_FILE(W0_FILE), .W1_FILE(W1_FILE),
        .W2_FILE(W2_FILE), .W3_FILE(W3_FILE)
    ) u_bot (
        .clk(clk), .rst_n(rst_n), .start(bot_start),
        .out_valid(b_valid), .out_data(b_data),
        .out_x(b_x), .out_y(b_y), .frame_end()
    );

    vertical_stitch_pp #(
        .W(2 * W - OVERLAP), .HTOP(H - 1), .VOVER(VOVER)
    ) u_vert (
        .clk(clk), .rst_n(rst_n),
        .top_valid(top_gated), .top_data(t_data), .top_x(t_x), .top_y(t_y),
        .bot_valid(bot_gated), .bot_data(b_data), .bot_x(b_x), .bot_y(b_y),
        .out_valid(out_valid), .out_data(out_data),
        .out_x(out_x), .out_y(out_y), .frame_end(frame_end)
    );

    // Single-cycle start pulses per pair.  A held-high start also works: the
    // next top pair starts only after the previous frame_end, so frames do
    // not overlap.  bot_started is cleared per frame.
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            top_start <= 0; bot_start <= 0; run <= 0; bot_started <= 0;
        end else begin
            top_start <= 0;
            bot_start <= 0;
            if (!run && start) begin
                top_start <= 1;
                run <= 1;
                bot_started <= 0;
            end
            if (run && !bot_started && top_row195) begin
                bot_start <= 1;
                bot_started <= 1;
            end
            if (frame_end) run <= 0;
        end
    end
endmodule
