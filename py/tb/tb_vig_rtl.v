`timescale 1ns/1ps
module tb_vig_rtl;
    localparam integer W = 512;
    localparam integer H = 256;
    localparam integer N = W * H;
    localparam VF = "G:/python-G/phd/photo/py/data/stage1/vmap_grid.mem";
`ifdef VIG_CURRENT
    localparam RF = "G:/python-G/phd/photo/py/data/stage1/ref_vig_cur.mem";
`else
    localparam RF = "G:/python-G/phd/photo/py/data/stage1/ref_vig_fix.mem";
`endif

    reg clk = 0;
    always #5 clk = ~clk;

    reg rst_n = 0;
    reg start = 0;
    reg in_valid = 0;
    reg [15:0] in_data = 0;
    reg [9:0] in_x = 0;
    reg [8:0] in_y = 0;

    wire out_valid;
    wire [15:0] out_data;
    wire [9:0] out_x;
    wire [8:0] out_y;

    reg [15:0] img [0:N-1];
    reg [15:0] ref [0:N-1];
    initial begin
        $readmemh("G:/python-G/phd/photo/py/data/stage1/lane.mem", img);
        $readmemh(RF, ref);
    end

    vignette_correct #(.W(W), .H(H), .N(64), .V_FILE(VF)) dut (
        .clk(clk), .rst_n(rst_n), .in_valid(in_valid), .in_data(in_data),
        .in_x(in_x), .in_y(in_y),
        .out_valid(out_valid), .out_data(out_data), .out_x(out_x), .out_y(out_y)
    );

    integer idx = 0;
    integer errors = 0;
    integer checked = 0;

    always @(posedge clk) begin
        if (!rst_n) begin
            in_valid <= 0; in_data <= 0; in_x <= 0; in_y <= 0;
            idx <= 0; errors <= 0; checked <= 0;
        end else begin
            if (start && idx < N) begin
                in_valid <= 1;
                in_data <= img[idx];
                in_x <= idx % W;
                in_y <= idx / W;
                idx <= idx + 1;
            end else begin
                in_valid <= 0;
            end

            if (out_valid) begin
                checked = checked + 1;
                if (out_data !== ref[out_y * W + out_x]) begin
                    errors = errors + 1;
                    if (errors < 10)
                        $display("VIG MISMATCH y=%0d x=%0d got=%0d exp=%0d",
                                 out_y, out_x, out_data, ref[out_y * W + out_x]);
                end
                if (checked == N) begin
                    $display("VIG DONE checked=%0d errors=%0d", checked, errors);
                    $finish;
                end
            end
        end
    end

    initial begin
        rst_n = 0;
        #100;
        rst_n = 1;
        #20;
        start = 1;
        #(N * 8 * 10);
        $display("VIG TIMEOUT checked=%0d errors=%0d", checked, errors);
        $finish;
    end
endmodule
