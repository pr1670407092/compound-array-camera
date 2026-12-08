`timescale 1ns/1ps
// C-CAL through the exact unified_top used by the calibration board build.
// Frame 0 runs with AWB/AE gains still at their reset value 4096, so the
// output must be bit-identical to the chain_top C-CAL reference.
module tb_cal_unified;
    reg clk = 0;
    reg rst_n = 0;

    wire        out_valid;
    wire [15:0] out_data;
    wire [9:0]  out_x;
    wire [8:0]  out_y;
    wire        frame_end;
    wire [15:0] g_r_mon, g_b_mon, ae_gain_mon, fv_mon;

    unified_top #(
        .W(512), .H(256), .OVERLAP(64),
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
        .POW_FILE("G:/python-G/phd/photo/py/data/a3bench/rtl/math/pow6_lut.mem"),
        .LOG_FILE("G:/python-G/phd/photo/py/data/a3bench/rtl/math/log2_lut.mem"),
        .EXP_FILE("G:/python-G/phd/photo/py/data/a3bench/rtl/math/exp2_lut.mem"),
        .PG_L(4096), .PO_L(0), .PG_R(4452), .PO_R(-130)
    ) dut (
        .clk(clk), .rst_n(rst_n),
        .out_valid(out_valid), .out_data(out_data), .out_x(out_x), .out_y(out_y),
        .frame_end(frame_end), .g_r_mon(g_r_mon), .g_b_mon(g_b_mon),
        .ae_gain_mon(ae_gain_mon), .fv_mon(fv_mon)
    );

    reg [15:0] ref [0:960*255-1];
    initial $readmemh("G:/python-G/phd/photo/py/data/stage1/chain/CAL/ref.mem", ref);

    integer errors = 0;
    integer checked = 0;

    always @(posedge clk) begin
        if (out_valid) begin
            if ((out_y <= 254) && (out_x >= 1) && (out_x <= 958)) begin
                checked = checked + 1;
                if (out_data !== ref[out_y * 960 + out_x]) begin
                    errors = errors + 1;
                    if (errors < 20)
                        $display("CAL_U MISMATCH y=%0d x=%0d got=%0d exp=%0d",
                                 out_y, out_x, out_data, ref[out_y * 960 + out_x]);
                end
            end
            if ((out_y == 254) && (out_x == 959)) begin
                $display("CAL_U DONE checked=%0d errors=%0d gR=%0d gB=%0d ae=%0d",
                         checked, errors, g_r_mon, g_b_mon, ae_gain_mon);
                $finish;
            end
        end
    end

    initial begin
        clk = 0;
        forever #5 clk = ~clk;
    end

    initial begin
        rst_n = 0;
        #100;
        rst_n = 1;
        #400000000;
        $display("CAL_U TIMEOUT checked=%0d errors=%0d", checked, errors);
        $finish;
    end
endmodule
