`timescale 1ns/1ps
// Calibration-enabled 2-lane board build: C-CAL composite tables
// (dead pixels + column NUC + vignette) and right-lane photometric correction.
module board_unified_cal_top (
    input  wire       sys_clk,
    input  wire       sys_rst_n,
    input  wire       key0,
    output wire [3:0] led,
    output wire       uart_txd
);
    board_unified_top #(
        .L_FILE("G:/python-G/phd/photo/py/data/stage1/chain/CAL/laneL.mem"),
        .R_FILE("G:/python-G/phd/photo/py/data/stage1/chain/CAL/laneR.mem"),
        .DL_FILE("G:/python-G/phd/photo/py/data/stage1/chain/CAL/deadL.mem"),
        .DR_FILE("G:/python-G/phd/photo/py/data/stage1/chain/CAL/deadR.mem"),
        .LB_FILE("G:/python-G/phd/photo/py/data/stage1/chain/CAL/nucbL.mem"),
        .LG_FILE("G:/python-G/phd/photo/py/data/stage1/chain/CAL/nucgL.mem"),
        .RB_FILE("G:/python-G/phd/photo/py/data/stage1/chain/CAL/nucbR.mem"),
        .RG_FILE("G:/python-G/phd/photo/py/data/stage1/chain/CAL/nucgR.mem"),
        .VL_FILE("G:/python-G/phd/photo/py/data/stage1/chain/CAL/vmapL.mem"),
        .VR_FILE("G:/python-G/phd/photo/py/data/stage1/chain/CAL/vmapR.mem"),
        .WGT_FILE("G:/python-G/phd/photo/py/data/stage1/chain/CAL/feather_w.mem"),
        .PG_L(4096), .PO_L(0), .PG_R(4452), .PO_R(-130)
    ) u_board (
        .sys_clk(sys_clk), .sys_rst_n(sys_rst_n), .key0(key0),
        .led(led), .uart_txd(uart_txd)
    );
endmodule
