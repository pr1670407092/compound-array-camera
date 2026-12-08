`timescale 1ns/1ps
// S2-RES-SCALE: 1024x512 mesh+bicubic lane proof (33x33 at 32/16 spacing).
// 524,288 px x ~39 clocks is ~20.5M clocks, so the timeout is raised.
module tb_mesh_bicubic_r2;
    localparam integer W = 1024;
    localparam integer H = 512;

    reg clk = 0;
    reg rst_n = 0;
    reg start = 0;
    wire out_valid;
    wire [15:0] out_data;
    wire [10:0] out_x;
    wire [9:0]  out_y;
    wire done;

    mesh_bicubic_lane #(
        .W(W), .H(H), .NX(33), .NY(33), .SHIFT_X(5), .SHIFT_Y(4),
        .SRC_FILE("G:/python-G/phd/photo/py/data/stage3_r2/img1024x512.mem"),
        .SX_FILE("G:/python-G/phd/photo/py/data/stage3_r2/sx33_r2.mem"),
        .SY_FILE("G:/python-G/phd/photo/py/data/stage3_r2/sy33_r2.mem"),
        .W0_FILE("G:/python-G/phd/photo/py/data/stage3/mb_w0.mem"),
        .W1_FILE("G:/python-G/phd/photo/py/data/stage3/mb_w1.mem"),
        .W2_FILE("G:/python-G/phd/photo/py/data/stage3/mb_w2.mem"),
        .W3_FILE("G:/python-G/phd/photo/py/data/stage3/mb_w3.mem")
    ) dut (
        .clk(clk), .rst_n(rst_n), .start(start),
        .out_valid(out_valid), .out_data(out_data),
        .out_x(out_x), .out_y(out_y), .done(done)
    );

    reg [15:0] ref [0:W*H-1];
    initial $readmemh("G:/python-G/phd/photo/py/data/stage3_r2/ref_mesh_bicubic_r2.mem", ref);

    integer checked = 0;
    integer errors = 0;

    always @(posedge clk) begin
        if (out_valid) begin
            if ((out_y * W + out_x) !== checked) begin
                errors = errors + 1;
                if (errors < 8)
                    $display("MB_R2_ORDER got_idx=%0d exp_idx=%0d", out_y * W + out_x, checked);
            end else if (out_data !== ref[out_y * W + out_x]) begin
                errors = errors + 1;
                if (errors < 8)
                    $display("MISMATCH y=%0d x=%0d got=%0d exp=%0d",
                             out_y, out_x, out_data, ref[out_y * W + out_x]);
            end
            checked = checked + 1;
        end
        if (done) begin
            $display("MB_R2 DONE checked=%0d errors=%0d", checked, errors);
            $finish;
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
        #100;
        start = 1;
        #500000000;
        $display("MB_R2 TIMEOUT checked=%0d errors=%0d", checked, errors);
        $finish;
    end
endmodule
