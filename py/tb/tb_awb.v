`timescale 1ns/1ps
module tb_awb;
    localparam integer W = 128;
    localparam integer H = 128;
    localparam integer N = W * H;
    localparam BAYER = "G:/python-G/phd/photo/py/data/a3bench/rtl/awb/bayer.mem";
    localparam POWF  = "G:/python-G/phd/photo/py/data/a3bench/rtl/math/pow6_lut.mem";
    localparam LOGF  = "G:/python-G/phd/photo/py/data/a3bench/rtl/math/log2_lut.mem";
    localparam EXPF  = "G:/python-G/phd/photo/py/data/a3bench/rtl/math/exp2_lut.mem";

    reg clk = 0, rst_n = 0;
    always #5 clk = ~clk;

    reg [15:0] img [0:N-1];
    initial $readmemh(BAYER, img);

    reg        in_valid = 0;
    reg [15:0] in_data = 0;
    reg [9:0]  in_x = 0;
    reg [8:0]  in_y = 0;
    integer n = 0;
    integer frame = 0;
    reg frame_end = 0;

    wire in_ready, stats_busy, stats_done;
    wire [39:0] sum_r, sum_gr, sum_gb, sum_b;
    wire [23:0] cnt_r, cnt_gr, cnt_gb, cnt_b;
    wire [23:0] clip_r, clip_gr, clip_gb, clip_b;
    wire [63:0] sog_sum_r, sog_sum_gr, sog_sum_gb, sog_sum_b;
    wire [23:0] sog_cnt_r, sog_cnt_gr, sog_cnt_gb, sog_cnt_b;
    wire [15:0] wp_r, wp_gr, wp_gb, wp_b;

    awb_stats #(.W(W), .H(H), .POW_FILE(POWF)) u_stats (
        .clk(clk), .rst_n(rst_n),
        .in_valid(in_valid), .in_data(in_data), .in_x(in_x), .in_y(in_y),
        .frame_end(frame_end), .in_ready(in_ready), .busy(stats_busy),
        .sum_r(sum_r), .sum_gr(sum_gr), .sum_gb(sum_gb), .sum_b(sum_b),
        .cnt_r(cnt_r), .cnt_gr(cnt_gr), .cnt_gb(cnt_gb), .cnt_b(cnt_b),
        .clip_r(clip_r), .clip_gr(clip_gr), .clip_gb(clip_gb), .clip_b(clip_b),
        .sog_sum_r(sog_sum_r), .sog_sum_gr(sog_sum_gr), .sog_sum_gb(sog_sum_gb), .sog_sum_b(sog_sum_b),
        .sog_cnt_r(sog_cnt_r), .sog_cnt_gr(sog_cnt_gr), .sog_cnt_gb(sog_cnt_gb), .sog_cnt_b(sog_cnt_b),
        .wp_r(wp_r), .wp_gr(wp_gr), .wp_gb(wp_gb), .wp_b(wp_b),
        .done(stats_done)
    );

    reg ctrl_start = 0;
    wire ctrl_done;
    wire [15:0] gain_r, gain_b;

    awb_ctrl #(.LOG_LUT(LOGF), .EXP_LUT(EXPF)) u_ctrl (
        .clk(clk), .rst_n(rst_n), .start(ctrl_start), .method(2'd2), .enable(1'b1),
        .sum_r(sum_r), .sum_gr(sum_gr), .sum_gb(sum_gb), .sum_b(sum_b),
        .cnt_r(cnt_r), .cnt_gr(cnt_gr), .cnt_gb(cnt_gb), .cnt_b(cnt_b),
        .sog_sum_r(sog_sum_r), .sog_sum_gr(sog_sum_gr), .sog_sum_gb(sog_sum_gb), .sog_sum_b(sog_sum_b),
        .sog_cnt_r(sog_cnt_r), .sog_cnt_gr(sog_cnt_gr), .sog_cnt_gb(sog_cnt_gb), .sog_cnt_b(sog_cnt_b),
        .wp_r(wp_r), .wp_gr(wp_gr), .wp_gb(wp_gb), .wp_b(wp_b),
        .gain_r_q12(gain_r), .gain_b_q12(gain_b), .done(ctrl_done)
    );

    reg [3:0] state;
    reg [7:0] wait_cnt;

    always @(posedge clk) begin
        if (!rst_n) begin
            state <= 0; in_valid <= 0; n <= 0; frame_end <= 0; ctrl_start <= 0; wait_cnt <= 0;
        end else begin
            frame_end <= 0;
            ctrl_start <= 0;
            case (state)
                4'd0: begin
                    if (n < N) begin
                        if (!in_valid && in_ready) begin
                            in_valid <= 1;
                            in_data <= img[n];
                            in_x <= n % W;
                            in_y <= n / W;
                        end else if (in_valid && in_ready) begin
                            in_valid <= 0;
                            n <= n + 1;
                        end
                    end else if (n == N && !in_valid) begin
                        state <= 1;
                        wait_cnt <= 0;
                    end
                end
                4'd1: begin
                    wait_cnt <= wait_cnt + 1;
                    if (wait_cnt == 5) begin
                        frame_end <= 1;
                        state <= 2;
                    end
                end
                4'd2: begin
                    if (stats_done) state <= 3;
                end
                4'd3: begin
                    ctrl_start <= 1;
                    state <= 4;
                end
                4'd4: begin
                    if (ctrl_done) begin
                        $display("AWB_FRAME %0d gain_r=%04x gain_b=%04x sog=%0d %0d %0d %0d", frame, gain_r, gain_b,
                                 sog_sum_r, sog_sum_gr, sog_sum_gb, sog_sum_b);
                        $display("AWB_SUMS %0d %0d %0d %0d cnt %0d %0d %0d %0d", sum_r, sum_gr, sum_gb, sum_b,
                                 cnt_r, cnt_gr, cnt_gb, cnt_b);
                        frame <= frame + 1;
                        n <= 0;
                        if (frame == 23) begin
                            $display("AWB_DONE");
                            $finish;
                        end else begin
                            state <= 0;
                        end
                    end
                end
            endcase
        end
    end

    initial begin
        rst_n = 0;
        repeat (10) @(posedge clk);
        rst_n = 1;
        #20_000_000;
        $display("AWB_TIMEOUT");
        $finish;
    end
endmodule
