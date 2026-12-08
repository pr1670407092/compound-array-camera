`timescale 1ns/1ps
module tb_bicubic;
    reg clk = 0;
    reg rst_n = 0;
    reg start = 0;
    wire out_valid;
    wire [15:0] out_data;
    wire [9:0] out_x;
    wire [8:0] out_y;
    wire done;

    bicubic_shift #(
        .W(64), .H(64), .IX(1), .IY(0), .FX(32768), .FY(16384),
        .SRC_FILE("G:/python-G/phd/photo/py/data/sim/bicubic/lane64.mem")
    ) dut (
        .clk(clk), .rst_n(rst_n), .start(start), .pause(1'b0),
        .out_valid(out_valid), .out_data(out_data), .out_x(out_x), .out_y(out_y), .done(done)
    );

    reg [15:0] ref [0:64*64-1];
    initial $readmemh("G:/python-G/phd/photo/py/data/sim/bicubic/ref64.mem", ref);

    integer errors = 0;
    integer checked = 0;

    always @(posedge clk) begin
        if (out_valid) begin
            checked = checked + 1;
            if (out_data !== ref[out_y * 64 + out_x]) begin
                errors = errors + 1;
                if (errors < 20)
                    $display("MISMATCH y=%0d x=%0d got=%0d exp=%0d", out_y, out_x, out_data, ref[out_y * 64 + out_x]);
            end
        end
        if (done) begin
            $display("BICUBIC DONE checked=%0d errors=%0d", checked, errors);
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
        $display("WEIGHTS wx=%0d %0d %0d %0d wy=%0d %0d %0d %0d",
                 dut.wx[0], dut.wx[1], dut.wx[2], dut.wx[3],
                 dut.wy[0], dut.wy[1], dut.wy[2], dut.wy[3]);
        start = 1;
        #20;
        start = 0;
        #2000000;
        $display("BICUBIC TIMEOUT checked=%0d errors=%0d", checked, errors);
        $finish;
    end
endmodule
