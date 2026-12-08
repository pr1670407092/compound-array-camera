`timescale 1ns/1ps
module tb_hires;
    reg clk = 0;
    reg rst_n = 0;
    reg start = 0;
    wire out_valid;
    wire [15:0] out_data;
    wire [9:0] out_x;
    wire [8:0] out_y;
    wire frame_end;

    hires_top dut (
        .clk(clk), .rst_n(rst_n), .start(start),
        .out_valid(out_valid), .out_data(out_data), .out_x(out_x), .out_y(out_y), .frame_end(frame_end)
    );

    reg [15:0] ref [0:960*64-1];
    initial $readmemh("G:/python-G/phd/photo/py/data/sim/C05/ref_top2.mem", ref);

    integer errors = 0;
    integer checked = 0;

    always @(posedge clk) begin
        if (out_valid) begin
            if (out_x >= 455 && out_x <= 460 && out_y == 0)
                $display("DBG x=%0d od=%0d t=%0d tr=%0d lq=%0d rq=%0d wq=%0d pv=%0d", out_x, out_data, dut.u_stitch.t, dut.u_stitch.t_r, dut.u_stitch.lq_r, dut.u_stitch.rq_r, dut.u_stitch.wq_r, dut.u_stitch.p_valid);
            if ((out_y <= 61) && (out_x >= 1) && (out_x <= 958)) begin
                checked = checked + 1;
                if (out_data !== ref[out_y * 960 + out_x]) begin
                    errors = errors + 1;
                    if (errors < 20)
                        $display("MISMATCH y=%0d x=%0d got=%0d exp=%0d", out_y, out_x, out_data, ref[out_y * 960 + out_x]);
                end
            end
            if ((out_y == 62) && (out_x == 959)) begin
                $display("HIRES DONE checked=%0d errors=%0d", checked, errors);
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
        #100;
        start = 1;
        #200000000;
        $display("HIRES TIMEOUT checked=%0d errors=%0d", checked, errors);
        $finish;
    end
endmodule
