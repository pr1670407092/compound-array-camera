`timescale 1ns/1ps
// 2-lane single-total-map demo: mesh Q8.8 -> 16-tap cubic -> hard stitch.
// Each lane carries its own 33x33 node tables; canvas placement is the
// overlap-64 stitch, so the nodes stay lane-local.
module hires_totalmap_top #(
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
    parameter integer OXW = $clog2(2 * W - OVERLAP),
    parameter L_FILE = "G:/python-G/phd/photo/py/data/stage3/laneL.mem",
    parameter R_FILE = "G:/python-G/phd/photo/py/data/stage3/laneR.mem",
    parameter WGT_FILE = "G:/python-G/phd/photo/py/data/stage3/feather_w.mem",
    parameter L_SX_FILE = "G:/python-G/phd/photo/py/data/stage3/mb_l_sx.mem",
    parameter L_SY_FILE = "G:/python-G/phd/photo/py/data/stage3/mb_l_sy.mem",
    parameter R_SX_FILE = "G:/python-G/phd/photo/py/data/stage3/mb_r_sx.mem",
    parameter R_SY_FILE = "G:/python-G/phd/photo/py/data/stage3/mb_r_sy.mem",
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
    output wire [YW-1:0] out_y,
    output reg         frame_end
);
    wire l_valid, r_valid;
    wire [15:0] l_data, r_data;
    wire [XW-1:0] l_x, r_x;
    wire [YW-1:0] l_y, r_y;
    wire l_done, r_done;
    wire row_done;
    reg  frame_run;

    mesh_bicubic_lane #(
        .W(W), .H(H), .NX(NX), .NY(NY),
        .SHIFT_X(SHIFT_X), .SHIFT_Y(SHIFT_Y),
        .XW(XW), .YW(YW), .AW(AW), .NW(NW),
        .SRC_FILE(L_FILE), .SX_FILE(L_SX_FILE), .SY_FILE(L_SY_FILE),
        .W0_FILE(W0_FILE), .W1_FILE(W1_FILE), .W2_FILE(W2_FILE), .W3_FILE(W3_FILE)
    ) u_l (
        .clk(clk), .rst_n(rst_n), .start(start),
        .out_valid(l_valid), .out_data(l_data), .out_x(l_x), .out_y(l_y), .done(l_done)
    );
    mesh_bicubic_lane #(
        .W(W), .H(H), .NX(NX), .NY(NY),
        .SHIFT_X(SHIFT_X), .SHIFT_Y(SHIFT_Y),
        .XW(XW), .YW(YW), .AW(AW), .NW(NW),
        .SRC_FILE(R_FILE), .SX_FILE(R_SX_FILE), .SY_FILE(R_SY_FILE),
        .W0_FILE(W0_FILE), .W1_FILE(W1_FILE), .W2_FILE(W2_FILE), .W3_FILE(W3_FILE)
    ) u_r (
        .clk(clk), .rst_n(rst_n), .start(start),
        .out_valid(r_valid), .out_data(r_data), .out_x(r_x), .out_y(r_y), .done(r_done)
    );

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) frame_end <= 0;
        else begin
            frame_end <= 0;
            if (row_done && (out_y == (H - 1))) frame_end <= 1;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) frame_run <= 0;
        else if (start) frame_run <= 1;
        else if (row_done && (out_y == (H - 1))) frame_run <= 0;
    end

    stitch_rowbuf_pp #(
        .W(W), .H(H), .OVERLAP(OVERLAP),
        .WGT_FILE(WGT_FILE)
    ) u_stitch (
        .clk(clk), .rst_n(rst_n), .run(frame_run), .y(l_y),
        .l_valid(l_valid), .l_data(l_data), .l_x(l_x),
        .r_valid(r_valid), .r_data(r_data), .r_x(r_x),
        .out_valid(out_valid), .out_data(out_data), .out_x(out_x), .out_y(out_y),
        .row_done(row_done)
    );
endmodule
