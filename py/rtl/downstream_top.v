`timescale 1ns/1ps
// Stages 3-4 on the stitched frame:
//   2x2 downsample -> IIR background -> 5x5 zero-mean matched filter
//   -> threshold + 8-connected CCL -> weighted centroids -> top N_ROI
//   components -> ROI pack.
//
// Deployment defaults: 16x16 half-resolution ROI (the same 32x32 full-res
// field as the previous 32x32 half-res window), N_ROI=8 (top-8), and the
// parity-aligned score start frame FIRST_SCORE_FRAME=9 (see ds_bg_iir.v).
// N_ROI=4 / ROI_W=ROI_H=32 remain buildable; the port list stays 8-wide and
// channels >= N_ROI read as zero.
module downstream_top #(
    parameter integer W = 960,
    parameter integer H = 448,
    parameter integer ALPHA_NUM = 13,
    parameter integer ALPHA_SHIFT = 8,
    parameter integer WARMUP_FRAMES = 8,
    parameter integer FIRST_SCORE_FRAME = 9,
    parameter integer ROI_W = 16,
    parameter integer ROI_H = 16,
    parameter integer N_ROI = 8,
    // THRESH: Q6 matched-score LSB, calibrated for 12-bit frames (0..4095),
    // 0.2 px/frame background motion; 450 = worst-case per-pixel Pfa ~3.4e-6
    // across four noise-only benchmark backgrounds (see tools/calibrate_rtl_thresh.py).
    parameter signed [26:0] THRESH = 27'sd450
)(
    input  wire        clk,
    input  wire        rst_n,
    input  wire        in_valid,
    input  wire [15:0] in_data,
    input  wire [9:0]  in_x,
    input  wire [8:0]  in_y,
    input  wire        frame_end,
    output wire        roi_frame_valid,
    output wire [15:0] roi_count,
    output wire [8:0]  roi0_x,
    output wire [7:0]  roi0_y,
    output wire signed [26:0] roi0_score,
    output wire [8:0]  roi1_x,
    output wire [7:0]  roi1_y,
    output wire signed [26:0] roi1_score,
    output wire [8:0]  roi2_x,
    output wire [7:0]  roi2_y,
    output wire signed [26:0] roi2_score,
    output wire [8:0]  roi3_x,
    output wire [7:0]  roi3_y,
    output wire signed [26:0] roi3_score,
    output wire [8:0]  roi4_x,
    output wire [7:0]  roi4_y,
    output wire signed [26:0] roi4_score,
    output wire [8:0]  roi5_x,
    output wire [7:0]  roi5_y,
    output wire signed [26:0] roi5_score,
    output wire [8:0]  roi6_x,
    output wire [7:0]  roi6_y,
    output wire signed [26:0] roi6_score,
    output wire [8:0]  roi7_x,
    output wire [7:0]  roi7_y,
    output wire signed [26:0] roi7_score,
    // Component box/area metadata for the UART packet (half-res pixels).
    output wire [8:0]  roi_w0,
    output wire [8:0]  roi_w1,
    output wire [8:0]  roi_w2,
    output wire [8:0]  roi_w3,
    output wire [8:0]  roi_w4,
    output wire [8:0]  roi_w5,
    output wire [8:0]  roi_w6,
    output wire [8:0]  roi_w7,
    output wire [7:0]  roi_h0,
    output wire [7:0]  roi_h1,
    output wire [7:0]  roi_h2,
    output wire [7:0]  roi_h3,
    output wire [7:0]  roi_h4,
    output wire [7:0]  roi_h5,
    output wire [7:0]  roi_h6,
    output wire [7:0]  roi_h7,
    output wire [17:0] roi_area0,
    output wire [17:0] roi_area1,
    output wire [17:0] roi_area2,
    output wire [17:0] roi_area3,
    output wire [17:0] roi_area4,
    output wire [17:0] roi_area5,
    output wire [17:0] roi_area6,
    output wire [17:0] roi_area7,
    output wire        roi_overflow,
    // ROI crop packager status (pixel stream stays on-chip; CRC proves readout)
    output wire               roi_pack_done,
    output wire [31:0]        roi_pack_crc,
    output wire [15:0]        roi_pack_frame_id,
    output wire [15:0]        roi_pack_count,
    output wire [8:0]         roi_pack_x0,
    output wire [8:0]         roi_pack_x1,
    output wire [8:0]         roi_pack_x2,
    output wire [8:0]         roi_pack_x3,
    output wire [8:0]         roi_pack_x4,
    output wire [8:0]         roi_pack_x5,
    output wire [8:0]         roi_pack_x6,
    output wire [8:0]         roi_pack_x7,
    output wire [7:0]         roi_pack_y0,
    output wire [7:0]         roi_pack_y1,
    output wire [7:0]         roi_pack_y2,
    output wire [7:0]         roi_pack_y3,
    output wire [7:0]         roi_pack_y4,
    output wire [7:0]         roi_pack_y5,
    output wire [7:0]         roi_pack_y6,
    output wire [7:0]         roi_pack_y7,
    output wire signed [26:0] roi_pack_s0,
    output wire signed [26:0] roi_pack_s1,
    output wire signed [26:0] roi_pack_s2,
    output wire signed [26:0] roi_pack_s3,
    output wire signed [26:0] roi_pack_s4,
    output wire signed [26:0] roi_pack_s5,
    output wire signed [26:0] roi_pack_s6,
    output wire signed [26:0] roi_pack_s7,
    output wire [31:0]        roi_pack_chk0,
    output wire [31:0]        roi_pack_chk1,
    output wire [31:0]        roi_pack_chk2,
    output wire [31:0]        roi_pack_chk3,
    output wire [31:0]        roi_pack_chk4,
    output wire [31:0]        roi_pack_chk5,
    output wire [31:0]        roi_pack_chk6,
    output wire [31:0]        roi_pack_chk7,
    output wire [3:0]         roi_pack_n
);
    localparam integer DW = W / 2;
    localparam integer DH = H / 2;

    wire         ds_valid;
    wire [15:0]  ds_data;
    wire [8:0]   ds_x;
    wire [7:0]   ds_y;
    wire         ds_frame_end;

    wire               bg_valid;
    wire signed [17:0] bg_score;
    wire [8:0]         bg_x;
    wire [7:0]         bg_y;

    wire               mf_valid;
    wire signed [26:0] mf_score;
    wire [8:0]         mf_x;
    wire [7:0]         mf_y;

    wire        ccl_valid;
    wire [15:0] ccl_count;
    wire [103:0] ccl_c0, ccl_c1, ccl_c2, ccl_c3;
    wire [103:0] ccl_c4, ccl_c5, ccl_c6, ccl_c7;
    wire        ccl_overflow;

    ds_downsample2 #(.W(W), .H(H)) u_ds (
        .clk(clk), .rst_n(rst_n),
        .in_valid(in_valid), .in_data(in_data), .in_x(in_x), .in_y(in_y),
        .frame_end(frame_end),
        .out_valid(ds_valid), .out_data(ds_data), .out_x(ds_x), .out_y(ds_y),
        .out_frame_end(ds_frame_end)
    );

    ds_bg_iir #(
        .DW(DW), .DH(DH), .ALPHA_NUM(ALPHA_NUM), .ALPHA_SHIFT(ALPHA_SHIFT),
        .WARMUP_FRAMES(WARMUP_FRAMES), .FIRST_SCORE_FRAME(FIRST_SCORE_FRAME)
    ) u_bg (
        .clk(clk), .rst_n(rst_n),
        .in_valid(ds_valid), .in_data(ds_data), .in_x(ds_x), .in_y(ds_y),
        .frame_end(ds_frame_end),
        .out_valid(bg_valid), .out_score(bg_score), .out_x(bg_x), .out_y(bg_y)
    );

    ds_matched5 #(.W(DW), .H(DH)) u_mf (
        .clk(clk), .rst_n(rst_n),
        .in_valid(bg_valid), .in_score(bg_score), .in_x(bg_x), .in_y(bg_y),
        .out_valid(mf_valid), .out_score(mf_score), .out_x(mf_x), .out_y(mf_y)
    );

    ds_ccl #(
        .W(DW), .H(DH), .MAX_RUNS(256), .MAX_LABELS(256),
        .FIFO_DEPTH(512), .THRESH(THRESH), .N_ROI(N_ROI)
    ) u_ccl (
        .clk(clk), .rst_n(rst_n),
        .in_valid(mf_valid), .in_score(mf_score), .in_x(mf_x), .in_y(mf_y),
        .out_valid(ccl_valid), .out_count(ccl_count),
        .out_c0(ccl_c0), .out_c1(ccl_c1), .out_c2(ccl_c2), .out_c3(ccl_c3),
        .out_c4(ccl_c4), .out_c5(ccl_c5), .out_c6(ccl_c6), .out_c7(ccl_c7),
        .out_overflow(ccl_overflow)
    );

    // ccl_c* layout: {cy_q4[11:0], cx_q4[12:0], area[17:0], ymax[7:0],
    //                 ymin[7:0], xmax[8:0], xmin[8:0], peak[26:0]}
    // cx/cy are Q4 weighted centroids in CCL input coordinates (value/16 is
    // the subpixel centre).  ds_matched5 has a two-pixel group delay in both
    // axes (its output at (x,y) is centred at (x-2,y-2)), so subtract 2 from
    // the integer part of each centroid for the ROI centre.
    wire [8:0] c0_xmin = ccl_c0[35:27];
    wire [8:0] c0_xmax = ccl_c0[44:36];
    wire [7:0] c0_ymin = ccl_c0[52:45];
    wire [7:0] c0_ymax = ccl_c0[60:53];
    wire [12:0] c0_cx = ccl_c0[91:79];
    wire [11:0] c0_cy = ccl_c0[103:92];
    wire [8:0] c0_roi_x = (|ccl_c0) ? (c0_cx[12:4] - 9'd2) : 9'd0;
    wire [7:0] c0_roi_y = (|ccl_c0) ? (c0_cy[11:4] - 8'd2) : 8'd0;
    wire [8:0] c0_w = (|ccl_c0) ? (c0_xmax - c0_xmin + 9'd1) : 9'd0;
    wire [7:0] c0_h = (|ccl_c0) ? (c0_ymax - c0_ymin + 8'd1) : 8'd0;

    wire [8:0] c1_xmin = ccl_c1[35:27];
    wire [8:0] c1_xmax = ccl_c1[44:36];
    wire [7:0] c1_ymin = ccl_c1[52:45];
    wire [7:0] c1_ymax = ccl_c1[60:53];
    wire [12:0] c1_cx = ccl_c1[91:79];
    wire [11:0] c1_cy = ccl_c1[103:92];
    wire [8:0] c1_roi_x = (|ccl_c1) ? (c1_cx[12:4] - 9'd2) : 9'd0;
    wire [7:0] c1_roi_y = (|ccl_c1) ? (c1_cy[11:4] - 8'd2) : 8'd0;
    wire [8:0] c1_w = (|ccl_c1) ? (c1_xmax - c1_xmin + 9'd1) : 9'd0;
    wire [7:0] c1_h = (|ccl_c1) ? (c1_ymax - c1_ymin + 8'd1) : 8'd0;

    wire [8:0] c2_xmin = ccl_c2[35:27];
    wire [8:0] c2_xmax = ccl_c2[44:36];
    wire [7:0] c2_ymin = ccl_c2[52:45];
    wire [7:0] c2_ymax = ccl_c2[60:53];
    wire [12:0] c2_cx = ccl_c2[91:79];
    wire [11:0] c2_cy = ccl_c2[103:92];
    wire [8:0] c2_roi_x = (|ccl_c2) ? (c2_cx[12:4] - 9'd2) : 9'd0;
    wire [7:0] c2_roi_y = (|ccl_c2) ? (c2_cy[11:4] - 8'd2) : 8'd0;
    wire [8:0] c2_w = (|ccl_c2) ? (c2_xmax - c2_xmin + 9'd1) : 9'd0;
    wire [7:0] c2_h = (|ccl_c2) ? (c2_ymax - c2_ymin + 8'd1) : 8'd0;

    wire [8:0] c3_xmin = ccl_c3[35:27];
    wire [8:0] c3_xmax = ccl_c3[44:36];
    wire [7:0] c3_ymin = ccl_c3[52:45];
    wire [7:0] c3_ymax = ccl_c3[60:53];
    wire [12:0] c3_cx = ccl_c3[91:79];
    wire [11:0] c3_cy = ccl_c3[103:92];
    wire [8:0] c3_roi_x = (|ccl_c3) ? (c3_cx[12:4] - 9'd2) : 9'd0;
    wire [7:0] c3_roi_y = (|ccl_c3) ? (c3_cy[11:4] - 8'd2) : 8'd0;
    wire [8:0] c3_w = (|ccl_c3) ? (c3_xmax - c3_xmin + 9'd1) : 9'd0;
    wire [7:0] c3_h = (|ccl_c3) ? (c3_ymax - c3_ymin + 8'd1) : 8'd0;

    wire [8:0] c4_xmin = ccl_c4[35:27];
    wire [8:0] c4_xmax = ccl_c4[44:36];
    wire [7:0] c4_ymin = ccl_c4[52:45];
    wire [7:0] c4_ymax = ccl_c4[60:53];
    wire [12:0] c4_cx = ccl_c4[91:79];
    wire [11:0] c4_cy = ccl_c4[103:92];
    wire [8:0] c4_roi_x = (|ccl_c4) ? (c4_cx[12:4] - 9'd2) : 9'd0;
    wire [7:0] c4_roi_y = (|ccl_c4) ? (c4_cy[11:4] - 8'd2) : 8'd0;
    wire [8:0] c4_w = (|ccl_c4) ? (c4_xmax - c4_xmin + 9'd1) : 9'd0;
    wire [7:0] c4_h = (|ccl_c4) ? (c4_ymax - c4_ymin + 8'd1) : 8'd0;

    wire [8:0] c5_xmin = ccl_c5[35:27];
    wire [8:0] c5_xmax = ccl_c5[44:36];
    wire [7:0] c5_ymin = ccl_c5[52:45];
    wire [7:0] c5_ymax = ccl_c5[60:53];
    wire [12:0] c5_cx = ccl_c5[91:79];
    wire [11:0] c5_cy = ccl_c5[103:92];
    wire [8:0] c5_roi_x = (|ccl_c5) ? (c5_cx[12:4] - 9'd2) : 9'd0;
    wire [7:0] c5_roi_y = (|ccl_c5) ? (c5_cy[11:4] - 8'd2) : 8'd0;
    wire [8:0] c5_w = (|ccl_c5) ? (c5_xmax - c5_xmin + 9'd1) : 9'd0;
    wire [7:0] c5_h = (|ccl_c5) ? (c5_ymax - c5_ymin + 8'd1) : 8'd0;

    wire [8:0] c6_xmin = ccl_c6[35:27];
    wire [8:0] c6_xmax = ccl_c6[44:36];
    wire [7:0] c6_ymin = ccl_c6[52:45];
    wire [7:0] c6_ymax = ccl_c6[60:53];
    wire [12:0] c6_cx = ccl_c6[91:79];
    wire [11:0] c6_cy = ccl_c6[103:92];
    wire [8:0] c6_roi_x = (|ccl_c6) ? (c6_cx[12:4] - 9'd2) : 9'd0;
    wire [7:0] c6_roi_y = (|ccl_c6) ? (c6_cy[11:4] - 8'd2) : 8'd0;
    wire [8:0] c6_w = (|ccl_c6) ? (c6_xmax - c6_xmin + 9'd1) : 9'd0;
    wire [7:0] c6_h = (|ccl_c6) ? (c6_ymax - c6_ymin + 8'd1) : 8'd0;

    wire [8:0] c7_xmin = ccl_c7[35:27];
    wire [8:0] c7_xmax = ccl_c7[44:36];
    wire [7:0] c7_ymin = ccl_c7[52:45];
    wire [7:0] c7_ymax = ccl_c7[60:53];
    wire [12:0] c7_cx = ccl_c7[91:79];
    wire [11:0] c7_cy = ccl_c7[103:92];
    wire [8:0] c7_roi_x = (|ccl_c7) ? (c7_cx[12:4] - 9'd2) : 9'd0;
    wire [7:0] c7_roi_y = (|ccl_c7) ? (c7_cy[11:4] - 8'd2) : 8'd0;
    wire [8:0] c7_w = (|ccl_c7) ? (c7_xmax - c7_xmin + 9'd1) : 9'd0;
    wire [7:0] c7_h = (|ccl_c7) ? (c7_ymax - c7_ymin + 8'd1) : 8'd0;

    assign roi_frame_valid = ccl_valid;
    assign roi_count       = ccl_count;
    assign roi0_x = c0_roi_x;
    assign roi0_y = c0_roi_y;
    assign roi0_score = ccl_c0[26:0];
    assign roi1_x = c1_roi_x;
    assign roi1_y = c1_roi_y;
    assign roi1_score = ccl_c1[26:0];
    assign roi2_x = c2_roi_x;
    assign roi2_y = c2_roi_y;
    assign roi2_score = ccl_c2[26:0];
    assign roi3_x = c3_roi_x;
    assign roi3_y = c3_roi_y;
    assign roi3_score = ccl_c3[26:0];
    assign roi4_x = c4_roi_x;
    assign roi4_y = c4_roi_y;
    assign roi4_score = ccl_c4[26:0];
    assign roi5_x = c5_roi_x;
    assign roi5_y = c5_roi_y;
    assign roi5_score = ccl_c5[26:0];
    assign roi6_x = c6_roi_x;
    assign roi6_y = c6_roi_y;
    assign roi6_score = ccl_c6[26:0];
    assign roi7_x = c7_roi_x;
    assign roi7_y = c7_roi_y;
    assign roi7_score = ccl_c7[26:0];

    assign roi_w0 = c0_w;
    assign roi_w1 = c1_w;
    assign roi_w2 = c2_w;
    assign roi_w3 = c3_w;
    assign roi_w4 = c4_w;
    assign roi_w5 = c5_w;
    assign roi_w6 = c6_w;
    assign roi_w7 = c7_w;
    assign roi_h0 = c0_h;
    assign roi_h1 = c1_h;
    assign roi_h2 = c2_h;
    assign roi_h3 = c3_h;
    assign roi_h4 = c4_h;
    assign roi_h5 = c5_h;
    assign roi_h6 = c6_h;
    assign roi_h7 = c7_h;
    assign roi_area0 = ccl_c0[78:61];
    assign roi_area1 = ccl_c1[78:61];
    assign roi_area2 = ccl_c2[78:61];
    assign roi_area3 = ccl_c3[78:61];
    assign roi_area4 = ccl_c4[78:61];
    assign roi_area5 = ccl_c5[78:61];
    assign roi_area6 = ccl_c6[78:61];
    assign roi_area7 = ccl_c7[78:61];
    assign roi_overflow = ccl_overflow;

    ds_roi_pack #(
        .DW(DW), .DH(DH), .ROI_W(ROI_W), .ROI_H(ROI_H), .N_ROI(N_ROI)
    ) u_pack (
        .clk(clk), .rst_n(rst_n),
        .in_valid(ds_valid), .in_data(ds_data),
        .in_x(ds_x), .in_y(ds_y), .in_frame_end(ds_frame_end),
        .cand_valid(ccl_valid), .cand_count(ccl_count),
        .cand_x0(c0_roi_x), .cand_x1(c1_roi_x),
        .cand_x2(c2_roi_x), .cand_x3(c3_roi_x),
        .cand_x4(c4_roi_x), .cand_x5(c5_roi_x),
        .cand_x6(c6_roi_x), .cand_x7(c7_roi_x),
        .cand_y0(c0_roi_y), .cand_y1(c1_roi_y),
        .cand_y2(c2_roi_y), .cand_y3(c3_roi_y),
        .cand_y4(c4_roi_y), .cand_y5(c5_roi_y),
        .cand_y6(c6_roi_y), .cand_y7(c7_roi_y),
        .cand_s0(ccl_c0[26:0]), .cand_s1(ccl_c1[26:0]),
        .cand_s2(ccl_c2[26:0]), .cand_s3(ccl_c3[26:0]),
        .cand_s4(ccl_c4[26:0]), .cand_s5(ccl_c5[26:0]),
        .cand_s6(ccl_c6[26:0]), .cand_s7(ccl_c7[26:0]),
        .pack_ready(1'b1),
        .pack_valid(), .pack_data(), .pack_sop(), .pack_eop(), .pack_idx(),
        .pack_done(roi_pack_done), .pack_crc(roi_pack_crc),
        .meta_frame_id(roi_pack_frame_id), .meta_count(roi_pack_count),
        .meta_x0(roi_pack_x0), .meta_x1(roi_pack_x1),
        .meta_x2(roi_pack_x2), .meta_x3(roi_pack_x3),
        .meta_x4(roi_pack_x4), .meta_x5(roi_pack_x5),
        .meta_x6(roi_pack_x6), .meta_x7(roi_pack_x7),
        .meta_y0(roi_pack_y0), .meta_y1(roi_pack_y1),
        .meta_y2(roi_pack_y2), .meta_y3(roi_pack_y3),
        .meta_y4(roi_pack_y4), .meta_y5(roi_pack_y5),
        .meta_y6(roi_pack_y6), .meta_y7(roi_pack_y7),
        .meta_s0(roi_pack_s0), .meta_s1(roi_pack_s1),
        .meta_s2(roi_pack_s2), .meta_s3(roi_pack_s3),
        .meta_s4(roi_pack_s4), .meta_s5(roi_pack_s5),
        .meta_s6(roi_pack_s6), .meta_s7(roi_pack_s7),
        .chk0(roi_pack_chk0), .chk1(roi_pack_chk1),
        .chk2(roi_pack_chk2), .chk3(roi_pack_chk3),
        .chk4(roi_pack_chk4), .chk5(roi_pack_chk5),
        .chk6(roi_pack_chk6), .chk7(roi_pack_chk7),
        .packed_n(roi_pack_n)
    );
endmodule
