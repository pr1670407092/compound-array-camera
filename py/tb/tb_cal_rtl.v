`timescale 1ns/1ps
module tb_cal_rtl;
    reg clk = 0;
    reg rst_n = 0;
    reg run = 0;
    reg [15:0] gain = 16'h1000;

    wire        out_valid;
    wire [15:0] out_data;
    wire [9:0]  out_x;
    wire [8:0]  out_y;
    wire        frame_end;
    wire [39:0] ae_sum;
    wire [17:0] ae_count;
    wire        ae_done;
    wire [15:0] ae_gain;

    chain_top #(
        .W(512), .H(256), .OVERLAP(64),
        .OFF_LX(0), .OFF_LY(0), .OFF_RX(0), .OFF_RY(0),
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
        .PG_L(4096), .PO_L(0), .PG_R(4452), .PO_R(-130),
        .WGT_FILE("G:/python-G/phd/photo/py/data/stage1/chain/CAL/feather_w.mem")
    ) dut (
        .clk(clk), .rst_n(rst_n), .run(run), .ae_en(1'b0), .gain_q12(gain),
        .out_valid(out_valid), .out_data(out_data), .out_x(out_x), .out_y(out_y),
        .frame_end(frame_end), .ae_sum(ae_sum), .ae_count(ae_count), .ae_done(ae_done),
        .ae_gain(ae_gain)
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
                        $display("CAL MISMATCH y=%0d x=%0d got=%0d exp=%0d",
                                 out_y, out_x, out_data, ref[out_y * 960 + out_x]);
                end
            end
            if ((out_y == 254) && (out_x == 959)) begin
                $display("CAL DONE checked=%0d errors=%0d", checked, errors);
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
        run = 1;
        #400000000;
        $display("CAL TIMEOUT checked=%0d errors=%0d", checked, errors);
        $finish;
    end
endmodule
