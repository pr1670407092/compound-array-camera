`timescale 1ns/1ps
// Bit-exact checker for one bicubic_shift configuration.
module bicubic_check #(
    parameter integer W = 64,
    parameter integer H = 64,
    parameter integer IX = 0,
    parameter integer IY = 0,
    parameter integer FX = 0,
    parameter integer FY = 0,
    parameter SRC_FILE = "",
    parameter REF_FILE = ""
)(
    input  wire clk,
    input  wire rst_n,
    input  wire start,
    output reg  all_done
);
    wire out_valid;
    wire [15:0] out_data;
    wire [9:0]  out_x;
    wire [8:0]  out_y;
    wire done;

    bicubic_shift #(
        .W(W), .H(H), .IX(IX), .IY(IY), .FX(FX), .FY(FY),
        .SRC_FILE(SRC_FILE)
    ) dut (
        .clk(clk), .rst_n(rst_n), .start(start), .pause(1'b0),
        .out_valid(out_valid), .out_data(out_data),
        .out_x(out_x), .out_y(out_y), .done(done)
    );

    reg [15:0] ref [0:W*H-1];
    initial $readmemh(REF_FILE, ref);

    integer checked = 0;
    integer errors = 0;
    initial all_done = 0;

    always @(posedge clk) begin
        if (out_valid && !all_done) begin
            if ((out_y * W + out_x) !== checked) begin
                errors = errors + 1;
                if (errors < 8)
                    $display("BIC_ORDER ix=%0d iy=%0d got_idx=%0d exp_idx=%0d",
                             IX, IY, out_y * W + out_x, checked);
            end else if (out_data !== ref[out_y * W + out_x]) begin
                errors = errors + 1;
                if (errors < 8)
                    $display("MISMATCH ix=%0d iy=%0d y=%0d x=%0d got=%0d exp=%0d",
                             IX, IY, out_y, out_x, out_data, ref[out_y * W + out_x]);
            end
            checked = checked + 1;
        end
        if (done && !all_done) begin
            all_done <= 1;
            $display("BIC_CFG ix=%0d iy=%0d fx=%0d fy=%0d checked=%0d errors=%0d",
                     IX, IY, FX, FY, checked, errors);
        end
    end
endmodule

module tb_bicubic_rtl;
    reg clk = 0;
    reg rst_n = 0;
    reg start = 0;
    wire d0, d1, d2, d3, d4, d5, d6, d7, d8;

    bicubic_check #(
        .W(64), .H(64), .IX(1), .IY(0), .FX(32768), .FY(16384),
        .SRC_FILE("G:/python-G/phd/photo/py/data/stage3/img64.mem"),
        .REF_FILE("G:/python-G/phd/photo/py/data/stage3/bic_a.mem")
    ) c0 (.clk(clk), .rst_n(rst_n), .start(start), .all_done(d0));

    bicubic_check #(
        .W(64), .H(64), .IX(-2), .IY(-3), .FX(49152), .FY(8192),
        .SRC_FILE("G:/python-G/phd/photo/py/data/stage3/img64.mem"),
        .REF_FILE("G:/python-G/phd/photo/py/data/stage3/bic_b.mem")
    ) c1 (.clk(clk), .rst_n(rst_n), .start(start), .all_done(d1));

    bicubic_check #(
        .W(64), .H(64), .IX(0), .IY(0), .FX(0), .FY(0),
        .SRC_FILE("G:/python-G/phd/photo/py/data/stage3/img64.mem"),
        .REF_FILE("G:/python-G/phd/photo/py/data/stage3/bic_c.mem")
    ) c2 (.clk(clk), .rst_n(rst_n), .start(start), .all_done(d2));

    bicubic_check #(
        .W(64), .H(64), .IX(2), .IY(1), .FX(16384), .FY(57344),
        .SRC_FILE("G:/python-G/phd/photo/py/data/stage3/img64.mem"),
        .REF_FILE("G:/python-G/phd/photo/py/data/stage3/bic_d.mem")
    ) c3 (.clk(clk), .rst_n(rst_n), .start(start), .all_done(d3));

    bicubic_check #(
        .W(64), .H(64), .IX(0), .IY(1), .FX(65535), .FY(32768),
        .SRC_FILE("G:/python-G/phd/photo/py/data/stage3/img64.mem"),
        .REF_FILE("G:/python-G/phd/photo/py/data/stage3/bic_e.mem")
    ) c4 (.clk(clk), .rst_n(rst_n), .start(start), .all_done(d4));

    bicubic_check #(
        .W(512), .H(16), .IX(1), .IY(1), .FX(24576), .FY(40960),
        .SRC_FILE("G:/python-G/phd/photo/py/data/stage3/img512.mem"),
        .REF_FILE("G:/python-G/phd/photo/py/data/stage3/bic_f.mem")
    ) c5 (.clk(clk), .rst_n(rst_n), .start(start), .all_done(d5));

    bicubic_check #(
        .W(512), .H(16), .IX(-2048), .IY(0), .FX(32768), .FY(0),
        .SRC_FILE("G:/python-G/phd/photo/py/data/stage3/img512.mem"),
        .REF_FILE("G:/python-G/phd/photo/py/data/stage3/bic_g.mem")
    ) c6 (.clk(clk), .rst_n(rst_n), .start(start), .all_done(d6));

    bicubic_check #(
        .W(64), .H(64), .IX(0), .IY(0), .FX(12345), .FY(54321),
        .SRC_FILE("G:/python-G/phd/photo/py/data/stage3/img64.mem"),
        .REF_FILE("G:/python-G/phd/photo/py/data/stage3/bic_h.mem")
    ) c7 (.clk(clk), .rst_n(rst_n), .start(start), .all_done(d7));

    bicubic_check #(
        .W(64), .H(64), .IX(1), .IY(0), .FX(46340), .FY(32768),
        .SRC_FILE("G:/python-G/phd/photo/py/data/stage3/img64.mem"),
        .REF_FILE("G:/python-G/phd/photo/py/data/stage3/bic_i.mem")
    ) c8 (.clk(clk), .rst_n(rst_n), .start(start), .all_done(d8));

    initial begin
        clk = 0;
        forever #5 clk = ~clk;
    end

    initial begin
        rst_n = 0;
        #100;
        rst_n = 1;
        #100;
        start = 1;
        wait (d0 && d1 && d2 && d3 && d4 && d5 && d6 && d7 && d8);
        #100;
        $display("BIC DONE checked=%0d errors=%0d",
                 c0.checked + c1.checked + c2.checked + c3.checked + c4.checked
                 + c5.checked + c6.checked + c7.checked + c8.checked,
                 c0.errors + c1.errors + c2.errors + c3.errors + c4.errors
                 + c5.errors + c6.errors + c7.errors + c8.errors);
        $finish;
    end
endmodule
