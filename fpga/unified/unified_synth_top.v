`timescale 1ns/1ps
module unified_synth_top (
    input  wire        clk,
    input  wire        rst_n,
    output wire        out_valid,
    output wire [15:0] out_data,
    output wire [9:0]  out_x,
    output wire [8:0]  out_y,
    output wire        frame_end,
    output wire [15:0] g_r_mon,
    output wire [15:0] g_b_mon,
    output wire [15:0] ae_gain_mon,
    output wire [15:0] fv_mon
);
    unified_top #(
        .W(512), .H(256), .OVERLAP(64),
        .L_FILE("G:/python-G/phd/photo/py/data/board/C05/laneL.mem"),
        .R_FILE("G:/python-G/phd/photo/py/data/board/C05/laneR.mem"),
        .DL_FILE("G:/python-G/phd/photo/py/data/board/C05/deadL.mem"),
        .DR_FILE("G:/python-G/phd/photo/py/data/board/C05/deadR.mem"),
        .LB_FILE("G:/python-G/phd/photo/py/data/board/C05/nucbL.mem"),
        .LG_FILE("G:/python-G/phd/photo/py/data/board/C05/nucgL.mem"),
        .RB_FILE("G:/python-G/phd/photo/py/data/board/C05/nucbR.mem"),
        .RG_FILE("G:/python-G/phd/photo/py/data/board/C05/nucgR.mem"),
        .VL_FILE("G:/python-G/phd/photo/py/data/board/C05/vmapL.mem"),
        .VR_FILE("G:/python-G/phd/photo/py/data/board/C05/vmapR.mem"),
        .WGT_FILE("G:/python-G/phd/photo/py/data/board/C05/feather_w.mem"),
        .POW_FILE("G:/python-G/phd/photo/py/data/a3bench/rtl/math/pow6_lut.mem"),
        .LOG_FILE("G:/python-G/phd/photo/py/data/a3bench/rtl/math/log2_lut.mem"),
        .EXP_FILE("G:/python-G/phd/photo/py/data/a3bench/rtl/math/exp2_lut.mem")
    ) u (
        .clk(clk), .rst_n(rst_n),
        .out_valid(out_valid), .out_data(out_data), .out_x(out_x), .out_y(out_y),
        .frame_end(frame_end), .g_r_mon(g_r_mon), .g_b_mon(g_b_mon),
        .ae_gain_mon(ae_gain_mon), .fv_mon(fv_mon)
    );
endmodule
