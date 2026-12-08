`timescale 1ns/1ps
module a3_synth_top (
    input  wire       sys_clk,
    input  wire       sys_rst_n,
    input  wire       key0,
    output wire [3:0] led,
    output wire       uart_txd
);
    a3_top #(
        .W(128), .H(128),
        .BAYER_FILE("G:/python-G/phd/photo/py/data/a3bench/rtl/awb/bayer.mem"),
        .POW_FILE("G:/python-G/phd/photo/py/data/a3bench/rtl/math/pow6_lut.mem"),
        .LOG_FILE("G:/python-G/phd/photo/py/data/a3bench/rtl/math/log2_lut.mem"),
        .EXP_FILE("G:/python-G/phd/photo/py/data/a3bench/rtl/math/exp2_lut.mem"),
        .KEY_N(20)
    ) u_a3 (
        .sys_clk(sys_clk), .sys_rst_n(sys_rst_n), .key0(key0), .led(led), .uart_txd(uart_txd)
    );
endmodule
