`timescale 1ns/1ps
module tb_mesh;
    reg clk = 0;
    reg rst_n = 0;
    reg start = 0;
    wire out_valid;
    wire [15:0] out_data;
    wire [9:0] out_x;
    wire [8:0] out_y;
    wire done;

    mesh_bilinear_lane #(
        .W(512), .H(256), .NX(32),
        .SRC_FILE("G:/python-G/phd/photo/py/data/sim/mesh/lane512.mem"),
        .SX_FILE("G:/python-G/phd/photo/py/data/sim/mesh/sx32.mem"),
        .SY_FILE("G:/python-G/phd/photo/py/data/sim/mesh/sy32.mem")
    ) dut (
        .clk(clk), .rst_n(rst_n), .start(start),
        .out_valid(out_valid), .out_data(out_data), .out_x(out_x), .out_y(out_y), .done(done)
    );

    reg [15:0] ref [0:512*256-1];
    initial $readmemh("G:/python-G/phd/photo/py/data/sim/mesh/ref512.mem", ref);

    integer errors = 0;
    integer checked = 0;

    always @(posedge clk) begin
        if (out_valid) begin
            checked = checked + 1;
            if (out_x == 128 && out_y == 0)
                $display("DBG sxq=%0d syq=%0d sx=%0d sy=%0d ffx=%0d ffy=%0d", dut.sx_q, dut.sy_q, dut.sx, dut.sy, dut.ffx, dut.ffy);
            if (out_data !== ref[out_y * 512 + out_x]) begin
                errors = errors + 1;
                if (errors < 20)
                    $display("MISMATCH y=%0d x=%0d got=%0d exp=%0d", out_y, out_x, out_data, ref[out_y * 512 + out_x]);
            end
        end
        if (done) begin
            $display("MESH DONE checked=%0d errors=%0d", checked, errors);
            $finish;
        end
    end

    initial begin
        clk = 0;
        forever #5 clk = ~clk;
    end

    initial begin
        rst_n = 0;
        #50;
        rst_n = 1;
        #20;
        start = 1;
        #20;
        start = 0;
        #20000000;
        $display("MESH TIMEOUT checked=%0d errors=%0d", checked, errors);
        $finish;
    end
endmodule
