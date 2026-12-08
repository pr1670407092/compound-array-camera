`timescale 1ns/1ps
module tb_awb_rtl;
    localparam integer W = 128;
    localparam integer H = 128;
    localparam integer N = W * H;
    localparam BAYER = "G:/python-G/phd/photo/py/data/a3bench/rtl/awb/bayer.mem";
    localparam POWF  = "G:/python-G/phd/photo/py/data/a3bench/rtl/math/pow6_lut.mem";
    localparam LOGF  = "G:/python-G/phd/photo/py/data/a3bench/rtl/math/log2_lut.mem";
    localparam EXPF  = "G:/python-G/phd/photo/py/data/a3bench/rtl/math/exp2_lut.mem";
`ifdef AWB_METHOD1
    localparam EG    = "G:/python-G/phd/photo/py/data/stage1/awb/exp_gain_sog6.mem";
    localparam [1:0] METHOD = 2'd1;
`elsif AWB_METHOD0
    localparam EG    = "G:/python-G/phd/photo/py/data/stage1/awb/exp_gain_gw.mem";
    localparam [1:0] METHOD = 2'd0;
`else
    localparam EG    = "G:/python-G/phd/photo/py/data/stage1/awb/exp_gain.mem";
    localparam [1:0] METHOD = 2'd2;
`endif
    localparam ES    = "G:/python-G/phd/photo/py/data/stage1/awb/exp_stats.mem";

    reg clk = 0, rst_n = 0;
    always #5 clk = ~clk;

    reg [15:0] img [0:N-1];
    initial $readmemh(BAYER, img);

    reg [15:0] egain_r [0:23];
    reg [15:0] egain_b [0:23];
    reg [39:0] e_sum_r, e_sum_gr, e_sum_gb, e_sum_b;
    reg [23:0] e_cnt_r, e_cnt_gr, e_cnt_gb, e_cnt_b;
    reg [23:0] e_clip_r, e_clip_gr, e_clip_gb, e_clip_b;
    reg [63:0] e_sog_r, e_sog_gr, e_sog_gb, e_sog_b;
    reg [23:0] e_sogc_r, e_sogc_gr, e_sogc_gb, e_sogc_b;
    reg [15:0] e_wp_r, e_wp_gr, e_wp_gb, e_wp_b;
    integer fd, i, rc;
    initial begin
        fd = $fopen(EG, "r");
        if (fd == 0) begin $display("AWB_NO_GAIN_FILE"); $finish; end
        for (i = 0; i < 24; i = i + 1)
            rc = $fscanf(fd, "%h %h\n", egain_r[i], egain_b[i]);
        $fclose(fd);
        fd = $fopen(ES, "r");
        if (fd == 0) begin $display("AWB_NO_STATS_FILE"); $finish; end
        rc = $fscanf(fd, "%h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h\n",
                     e_sum_r, e_sum_gr, e_sum_gb, e_sum_b,
                     e_cnt_r, e_cnt_gr, e_cnt_gb, e_cnt_b,
                     e_clip_r, e_clip_gr, e_clip_gb, e_clip_b,
                     e_sog_r, e_sog_gr, e_sog_gb, e_sog_b,
                     e_sogc_r, e_sogc_gr, e_sogc_gb, e_sogc_b,
                     e_wp_r, e_wp_gr, e_wp_gb, e_wp_b);
        $fclose(fd);
    end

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
    wire ctrl_done, ctrl_zero;
    wire [15:0] gain_r, gain_b;

    awb_ctrl #(.LOG_LUT(LOGF), .EXP_LUT(EXPF)) u_ctrl (
        .clk(clk), .rst_n(rst_n), .start(ctrl_start), .method(METHOD), .enable(1'b1),
        .sum_r(sum_r), .sum_gr(sum_gr), .sum_gb(sum_gb), .sum_b(sum_b),
        .cnt_r(cnt_r), .cnt_gr(cnt_gr), .cnt_gb(cnt_gb), .cnt_b(cnt_b),
        .sog_sum_r(sog_sum_r), .sog_sum_gr(sog_sum_gr), .sog_sum_gb(sog_sum_gb), .sog_sum_b(sog_sum_b),
        .sog_cnt_r(sog_cnt_r), .sog_cnt_gr(sog_cnt_gr), .sog_cnt_gb(sog_cnt_gb), .sog_cnt_b(sog_cnt_b),
        .wp_r(wp_r), .wp_gr(wp_gr), .wp_gb(wp_gb), .wp_b(wp_b),
        .gain_r_q12(gain_r), .gain_b_q12(gain_b), .zero_eff(ctrl_zero), .done(ctrl_done)
    );

    reg [3:0] state;
    reg [7:0] wait_cnt;
    integer errors = 0;

    always @(posedge clk) begin
        if (!rst_n) begin
            state <= 0; in_valid <= 0; n <= 0; frame_end <= 0; ctrl_start <= 0; wait_cnt <= 0;
            errors <= 0;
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
                    if (stats_done) begin
                        if ((sum_r !== e_sum_r) || (sum_gr !== e_sum_gr) ||
                            (sum_gb !== e_sum_gb) || (sum_b !== e_sum_b) ||
                            (cnt_r !== e_cnt_r) || (cnt_gr !== e_cnt_gr) ||
                            (cnt_gb !== e_cnt_gb) || (cnt_b !== e_cnt_b) ||
                            (clip_r !== e_clip_r) || (clip_gr !== e_clip_gr) ||
                            (clip_gb !== e_clip_gb) || (clip_b !== e_clip_b) ||
                            (sog_sum_r !== e_sog_r) || (sog_sum_gr !== e_sog_gr) ||
                            (sog_sum_gb !== e_sog_gb) || (sog_sum_b !== e_sog_b) ||
                            (sog_cnt_r !== e_sogc_r) || (sog_cnt_gr !== e_sogc_gr) ||
                            (sog_cnt_gb !== e_sogc_gb) || (sog_cnt_b !== e_sogc_b) ||
                            (wp_r !== e_wp_r) || (wp_gr !== e_wp_gr) ||
                            (wp_gb !== e_wp_gb) || (wp_b !== e_wp_b)) begin
                            errors = errors + 1;
                            $display("AWB STAT MISMATCH frame=%0d", frame);
                            $display("  sum %h %h %h %h exp %h %h %h %h", sum_r, sum_gr, sum_gb, sum_b,
                                     e_sum_r, e_sum_gr, e_sum_gb, e_sum_b);
                            $display("  cnt %h %h %h %h exp %h %h %h %h", cnt_r, cnt_gr, cnt_gb, cnt_b,
                                     e_cnt_r, e_cnt_gr, e_cnt_gb, e_cnt_b);
                            $display("  sog %h %h %h %h exp %h %h %h %h", sog_sum_r, sog_sum_gr,
                                     sog_sum_gb, sog_sum_b, e_sog_r, e_sog_gr, e_sog_gb, e_sog_b);
                            $display("  wp %h %h %h %h exp %h %h %h %h", wp_r, wp_gr, wp_gb, wp_b,
                                     e_wp_r, e_wp_gr, e_wp_gb, e_wp_b);
                        end
                        state <= 3;
                    end
                end
                4'd3: begin
                    ctrl_start <= 1;
                    state <= 4;
                end
                4'd4: begin
                    if (ctrl_done) begin
                        if (ctrl_zero !== 1'b0) begin
                            errors = errors + 1;
                            $display("AWB ZERO_EFF UNEXPECTED frame=%0d", frame);
                        end
                        if ((gain_r !== egain_r[frame]) || (gain_b !== egain_b[frame])) begin
                            errors = errors + 1;
                            $display("AWB GAIN MISMATCH frame=%0d got %04x %04x exp %04x %04x",
                                     frame, gain_r, gain_b, egain_r[frame], egain_b[frame]);
                        end
                        frame = frame + 1;
                        n = 0;
                        if (frame == 24) begin
                            if (errors == 0) $display("AWB_PASS method=%0d frames=%0d", METHOD, frame);
                            else $display("AWB_FAIL method=%0d errors=%0d", METHOD, errors);
                            $finish;
                        end else begin
                            state <= 0;
                        end
                    end
                end
                default: state <= 0;
            endcase
        end
    end

    initial begin
        rst_n = 0;
        repeat (10) @(posedge clk);
        rst_n = 1;
        #20_000_000;
        $display("AWB_TIMEOUT frame=%0d errors=%0d", frame, errors);
        $finish;
    end
endmodule
