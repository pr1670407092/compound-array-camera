`timescale 1ns/1ps
module chain_top_synth (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        run,
    input  wire        ae_en,
    input  wire [15:0] gain_q12,
    output wire        out_valid,
    output wire [15:0] out_data,
    output wire [9:0]  out_x,
    output wire [8:0]  out_y,
    output wire        frame_end,
    output wire [39:0] ae_sum,
    output wire [17:0] ae_count,
    output wire        ae_done
);
    chain_top #(
        .W(512), .H(256), .OVERLAP(64),
        .OFF_LX(0), .OFF_LY(0), .OFF_RX(0), .OFF_RY(0),
        .L_FILE("G:/python-G/phd/photo/py/data/synth/C03/laneL.mem"),
        .R_FILE("G:/python-G/phd/photo/py/data/synth/C03/laneR.mem"),
        .DL_FILE("G:/python-G/phd/photo/py/data/synth/C03/deadL.mem"),
        .DR_FILE("G:/python-G/phd/photo/py/data/synth/C03/deadR.mem"),
        .LB_FILE("G:/python-G/phd/photo/py/data/synth/C03/nucbL.mem"),
        .LG_FILE("G:/python-G/phd/photo/py/data/synth/C03/nucgL.mem"),
        .RB_FILE("G:/python-G/phd/photo/py/data/synth/C03/nucbR.mem"),
        .RG_FILE("G:/python-G/phd/photo/py/data/synth/C03/nucgR.mem"),
        .VL_FILE("G:/python-G/phd/photo/py/data/synth/C03/vmapL.mem"),
        .VR_FILE("G:/python-G/phd/photo/py/data/synth/C03/vmapR.mem"),
        .PG_L(4096), .PO_L(0), .PG_R(4096), .PO_R(0),
        .WGT_FILE("G:/python-G/phd/photo/py/data/synth/C03/feather_w.mem")
    ) dut (
        .clk(clk), .rst_n(rst_n), .run(run), .ae_en(ae_en), .gain_q12(gain_q12),
        .out_valid(out_valid), .out_data(out_data), .out_x(out_x), .out_y(out_y),
        .frame_end(frame_end), .ae_sum(ae_sum), .ae_count(ae_count), .ae_done(ae_done)
    );
endmodule
