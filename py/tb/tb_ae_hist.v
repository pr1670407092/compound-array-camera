`timescale 1ns/1ps
module tb_ae_hist;
    localparam integer N = 128 * 128;
    localparam IMG = "G:/python-G/phd/photo/py/data/a3bench/rtl/ae/img.mem";
    localparam ES  = "G:/python-G/phd/photo/py/data/stage1/ae/exp_hist.mem";

    reg clk = 0, rst_n = 0;
    always #5 clk = ~clk;
    reg [15:0] img [0:N-1];
    initial $readmemh(IMG, img);

    reg [39:0] e_sum;
    reg [23:0] e_count, e_clip, e_under;
    reg [15:0] e_p50, e_p99;
    integer efd, erc;
    initial begin
        efd = $fopen(ES, "r");
        if (efd == 0) begin $display("AEH_NO_EXPECTED"); $finish; end
        erc = $fscanf(efd, "%h %h %h %h %h %h\n", e_sum, e_count, e_clip, e_under, e_p50, e_p99);
        $fclose(efd);
    end

    reg in_valid = 0;
    reg [15:0] in_data = 0;
    reg frame_end = 0;
    integer n = 0;
    wire in_ready, busy, done;
    wire [39:0] sum;
    wire [23:0] count, clip_cnt, under_cnt;
    wire [15:0] p50, p99;

    ae_hist u_hist (
        .clk(clk), .rst_n(rst_n), .in_valid(in_valid), .in_data(in_data),
        .frame_end(frame_end), .in_ready(in_ready), .busy(busy),
        .sum(sum), .count(count), .clip_cnt(clip_cnt), .under_cnt(under_cnt),
        .p50_q16(p50), .p99_q16(p99), .done(done)
    );

    reg [3:0] state;
    reg [7:0] w;

    always @(posedge clk) begin
        if (!rst_n) begin
            state <= 0; in_valid <= 0; frame_end <= 0; n <= 0; w <= 0;
        end else begin
            frame_end <= 0;
            case (state)
                4'd0: begin
                    if (n < N) begin
                        if (!in_valid && in_ready) begin
                            in_valid <= 1; in_data <= img[n];
                        end else if (in_valid && in_ready) begin
                            in_valid <= 0; n <= n + 1;
                        end
                    end else if (!in_valid) begin
                        state <= 1; w <= 0;
                    end
                end
                4'd1: begin
                    w <= w + 1;
                    if (w == 5) begin frame_end <= 1; state <= 2; end
                end
                4'd2: if (done) begin
                    $display("AEH sum=%0d count=%0d clip=%0d under=%0d p50=%0d p99=%0d", sum, count, clip_cnt, under_cnt, p50, p99);
                    if ((sum !== e_sum) || (count !== e_count) || (clip_cnt !== e_clip) ||
                        (under_cnt !== e_under) || (p50 !== e_p50) || (p99 !== e_p99)) begin
                        $display("AEH_FAIL exp sum=%0d count=%0d clip=%0d under=%0d p50=%0d p99=%0d",
                                 e_sum, e_count, e_clip, e_under, e_p50, e_p99);
                    end else begin
                        $display("AEH_PASS");
                    end
                    $finish;
                end
            endcase
        end
    end

    initial begin
        rst_n = 0;
        repeat (10) @(posedge clk);
        rst_n = 1;
        #2_000_000;
        $display("AEH_TIMEOUT");
        $finish;
    end
endmodule
