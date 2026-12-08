`timescale 1ns/1ps
module tb_win;
    reg clk = 0;
    reg rst_n = 0;
    reg valid = 0;
    reg [15:0] data = 0;
    reg sof = 0, eol = 0;

    wire out_valid;
    wire [15:0] w00,w01,w02,w10,w11,w12,w20,w21,w22;
    wire [9:0] out_x;
    wire [8:0] out_y;

    win3x3 #(.W(8), .H(4)) dut (
        .clk(clk), .rst_n(rst_n),
        .in_valid(valid), .in_data(data), .in_sof(sof), .in_eol(eol),
        .out_valid(out_valid),
        .w00(w00), .w01(w01), .w02(w02),
        .w10(w10), .w11(w11), .w12(w12),
        .w20(w20), .w21(w21), .w22(w22),
        .out_x(out_x), .out_y(out_y)
    );

    integer y, x;

    always @(posedge clk) begin
        if (out_valid)
            $display("OUT y=%0d x=%0d w11=%0d w10=%0d w12=%0d w01=%0d w21=%0d",
                     out_y, out_x, w11, w10, w12, w01, w21);
    end

    initial begin
        clk = 0;
        forever #5 clk = ~clk;
    end

    initial begin
        rst_n = 0;
        repeat (3) @(posedge clk);
        rst_n = 1;
        for (y = 0; y < 4; y = y + 1) begin
            for (x = 0; x <= 8; x = x + 1) begin
                valid = 1;
                data = y * 100 + x;
                sof = (y == 0) && (x == 0);
                eol = (x == 8);
                @(posedge clk);
            end
        end
        valid = 0; sof = 0; eol = 0;
        repeat (3) @(posedge clk);
        $finish;
    end
endmodule
