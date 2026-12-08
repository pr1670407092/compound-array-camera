`timescale 1ns/1ps
// S1-B zero-effective behavior: dark and saturated frames must hold the
// previous gain (0x1000 at reset) and raise zero_eff; a valid frame resumes
// the IIR update.  All three methods run in parallel on the same stats.
module tb_awb_edge;
    localparam integer W = 128;
    localparam integer H = 128;
    localparam integer N = W * H;
    localparam NPIX = 4096;
    localparam POWF  = "G:/python-G/phd/photo/py/data/a3bench/rtl/math/pow6_lut.mem";
    localparam LOGF  = "G:/python-G/phd/photo/py/data/a3bench/rtl/math/log2_lut.mem";
    localparam EXPF  = "G:/python-G/phd/photo/py/data/a3bench/rtl/math/exp2_lut.mem";

    reg clk = 0, rst_n = 0;
    always #5 clk = ~clk;

    reg        in_valid = 0;
    reg [15:0] in_data = 0;
    reg [9:0]  in_x = 0;
    reg [8:0]  in_y = 0;
    integer n = 0;
    integer frame = 0;
    reg frame_end = 0;

    wire in_ready, stats_done;
    wire [39:0] sum_r, sum_gr, sum_gb, sum_b;
    wire [23:0] cnt_r, cnt_gr, cnt_gb, cnt_b;
    wire [23:0] clip_r, clip_gr, clip_gb, clip_b;
    wire [63:0] sog_sum_r, sog_sum_gr, sog_sum_gb, sog_sum_b;
    wire [23:0] sog_cnt_r, sog_cnt_gr, sog_cnt_gb, sog_cnt_b;
    wire [15:0] wp_r, wp_gr, wp_gb, wp_b;

    awb_stats #(.W(W), .H(H), .POW_FILE(POWF)) u_stats (
        .clk(clk), .rst_n(rst_n),
        .in_valid(in_valid), .in_data(in_data), .in_x(in_x), .in_y(in_y),
        .frame_end(frame_end), .in_ready(in_ready), .busy(),
        .sum_r(sum_r), .sum_gr(sum_gr), .sum_gb(sum_gb), .sum_b(sum_b),
        .cnt_r(cnt_r), .cnt_gr(cnt_gr), .cnt_gb(cnt_gb), .cnt_b(cnt_b),
        .clip_r(clip_r), .clip_gr(clip_gr), .clip_gb(clip_gb), .clip_b(clip_b),
        .sog_sum_r(sog_sum_r), .sog_sum_gr(sog_sum_gr), .sog_sum_gb(sog_sum_gb), .sog_sum_b(sog_sum_b),
        .sog_cnt_r(sog_cnt_r), .sog_cnt_gr(sog_cnt_gr), .sog_cnt_gb(sog_cnt_gb), .sog_cnt_b(sog_cnt_b),
        .wp_r(wp_r), .wp_gr(wp_gr), .wp_gb(wp_gb), .wp_b(wp_b),
        .done(stats_done)
    );

    reg ctrl_start = 0;
    wire done0, done1, done2, ze0, ze1, ze2;
    wire [15:0] gr0, gb0, gr1, gb1, gr2, gb2;

    awb_ctrl #(.LOG_LUT(LOGF), .EXP_LUT(EXPF)) u_gw (
        .clk(clk), .rst_n(rst_n), .start(ctrl_start), .method(2'd0), .enable(1'b1),
        .sum_r(sum_r), .sum_gr(sum_gr), .sum_gb(sum_gb), .sum_b(sum_b),
        .cnt_r(cnt_r), .cnt_gr(cnt_gr), .cnt_gb(cnt_gb), .cnt_b(cnt_b),
        .sog_sum_r(sog_sum_r), .sog_sum_gr(sog_sum_gr), .sog_sum_gb(sog_sum_gb), .sog_sum_b(sog_sum_b),
        .sog_cnt_r(sog_cnt_r), .sog_cnt_gr(sog_cnt_gr), .sog_cnt_gb(sog_cnt_gb), .sog_cnt_b(sog_cnt_b),
        .wp_r(wp_r), .wp_gr(wp_gr), .wp_gb(wp_gb), .wp_b(wp_b),
        .gain_r_q12(gr0), .gain_b_q12(gb0), .zero_eff(ze0), .done(done0)
    );

    awb_ctrl #(.LOG_LUT(LOGF), .EXP_LUT(EXPF)) u_sog (
        .clk(clk), .rst_n(rst_n), .start(ctrl_start), .method(2'd1), .enable(1'b1),
        .sum_r(sum_r), .sum_gr(sum_gr), .sum_gb(sum_gb), .sum_b(sum_b),
        .cnt_r(cnt_r), .cnt_gr(cnt_gr), .cnt_gb(cnt_gb), .cnt_b(cnt_b),
        .sog_sum_r(sog_sum_r), .sog_sum_gr(sog_sum_gr), .sog_sum_gb(sog_sum_gb), .sog_sum_b(sog_sum_b),
        .sog_cnt_r(sog_cnt_r), .sog_cnt_gr(sog_cnt_gr), .sog_cnt_gb(sog_cnt_gb), .sog_cnt_b(sog_cnt_b),
        .wp_r(wp_r), .wp_gr(wp_gr), .wp_gb(wp_gb), .wp_b(wp_b),
        .gain_r_q12(gr1), .gain_b_q12(gb1), .zero_eff(ze1), .done(done1)
    );

    awb_ctrl #(.LOG_LUT(LOGF), .EXP_LUT(EXPF)) u_wp (
        .clk(clk), .rst_n(rst_n), .start(ctrl_start), .method(2'd2), .enable(1'b1),
        .sum_r(sum_r), .sum_gr(sum_gr), .sum_gb(sum_gb), .sum_b(sum_b),
        .cnt_r(cnt_r), .cnt_gr(cnt_gr), .cnt_gb(cnt_gb), .cnt_b(cnt_b),
        .sog_sum_r(sog_sum_r), .sog_sum_gr(sog_sum_gr), .sog_sum_gb(sog_sum_gb), .sog_sum_b(sog_sum_b),
        .sog_cnt_r(sog_cnt_r), .sog_cnt_gr(sog_cnt_gr), .sog_cnt_gb(sog_cnt_gb), .sog_cnt_b(sog_cnt_b),
        .wp_r(wp_r), .wp_gr(wp_gr), .wp_gb(wp_gb), .wp_b(wp_b),
        .gain_r_q12(gr2), .gain_b_q12(gb2), .zero_eff(ze2), .done(done2)
    );

    function [15:0] pix_val;
        input integer f;
        input [9:0] x;
        input [8:0] y;
        reg [1:0] ph;
        begin
            ph = {y[0], x[0]};
            if (f == 0 || f == 3) pix_val = 16'h0000;
            else if (f == 1 || f == 4) pix_val = 16'hFFFF;
            else case (ph)
                2'd0: pix_val = 16'h2000;
                2'd1: pix_val = 16'h4000;
                2'd2: pix_val = 16'h4000;
                default: pix_val = 16'h1000;
            endcase
        end
    endfunction

    reg [3:0] state;
    reg [7:0] wait_cnt;
    reg seen0 = 0, seen1 = 0, seen2 = 0;
    integer errors = 0;
    integer checks = 0;

    task check_gain;
        input integer f;
        input [15:0] e_r, e_b;
        input e_ze;
        begin
            checks = checks + 2;
            if ((gr0 !== e_r) || (gb0 !== e_b) || (gr1 !== e_r) || (gb1 !== e_b) ||
                (gr2 !== e_r) || (gb2 !== e_b)) begin
                errors = errors + 1;
                $display("AWB_EDGE GAIN MISMATCH frame=%0d got %04x/%04x %04x/%04x %04x/%04x exp %04x/%04x",
                         f, gr0, gb0, gr1, gb1, gr2, gb2, e_r, e_b);
            end
            if ((ze0 !== e_ze) || (ze1 !== e_ze) || (ze2 !== e_ze)) begin
                errors = errors + 1;
                $display("AWB_EDGE ZERO MISMATCH frame=%0d got %0d%0d%0d exp %0d", f, ze0, ze1, ze2, e_ze);
            end
        end
    endtask

    task check_stats;
        input integer f;
        begin
            checks = checks + 1;
            if ((cnt_r !== ((f == 2 || f == 5) ? NPIX : 0)) ||
                (cnt_gr !== ((f == 2 || f == 5) ? NPIX : 0)) ||
                (cnt_gb !== ((f == 2 || f == 5) ? NPIX : 0)) ||
                (cnt_b  !== ((f == 2 || f == 5) ? NPIX : 0))) begin
                errors = errors + 1;
                $display("AWB_EDGE CNT MISMATCH frame=%0d %0d %0d %0d %0d",
                         f, cnt_r, cnt_gr, cnt_gb, cnt_b);
            end
            if ((clip_r !== ((f == 1 || f == 4) ? NPIX : 0)) ||
                (clip_b !== ((f == 1 || f == 4) ? NPIX : 0))) begin
                errors = errors + 1;
                $display("AWB_EDGE CLIP MISMATCH frame=%0d %0d %0d", f, clip_r, clip_b);
            end
            if ((sog_cnt_r !== ((f == 2 || f == 5) ? NPIX : 0)) ||
                (sog_cnt_gr !== ((f == 2 || f == 5) ? NPIX : 0))) begin
                errors = errors + 1;
                $display("AWB_EDGE SOGCNT MISMATCH frame=%0d %0d %0d", f, sog_cnt_r, sog_cnt_gr);
            end
            if (f == 2 || f == 5) begin
                if ((wp_r !== 16'd8224) || (wp_gr !== 16'd16448) ||
                    (wp_gb !== 16'd16448) || (wp_b !== 16'd4112)) begin
                    errors = errors + 1;
                    $display("AWB_EDGE WP MISMATCH frame=%0d %0d %0d %0d %0d",
                             f, wp_r, wp_gr, wp_gb, wp_b);
                end
            end else if ((wp_r | wp_gr | wp_gb | wp_b) !== 16'd0) begin
                errors = errors + 1;
                $display("AWB_EDGE WP NONZERO frame=%0d %0d %0d %0d %0d",
                         f, wp_r, wp_gr, wp_gb, wp_b);
            end
        end
    endtask

    always @(posedge clk) begin
        if (!rst_n) begin
            state <= 0; in_valid <= 0; n <= 0; frame_end <= 0; ctrl_start <= 0; wait_cnt <= 0;
            errors <= 0; checks <= 0; frame <= 0; seen0 <= 0; seen1 <= 0; seen2 <= 0;
        end else begin
            frame_end <= 0;
            ctrl_start <= 0;
            case (state)
                4'd0: begin
                    if (n < N) begin
                        if (!in_valid && in_ready) begin
                            in_valid <= 1;
                            in_data <= pix_val(frame, n % W, n / W);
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
                        check_stats(frame);
                        state <= 3;
                    end
                end
                4'd3: begin
                    ctrl_start <= 1;
                    state <= 4;
                end
                4'd4: begin
                    if (done0) seen0 <= 1;
                    if (done1) seen1 <= 1;
                    if (done2) seen2 <= 1;
                    if ((seen0 || done0) && (seen1 || done1) && (seen2 || done2)) begin
                        seen0 <= 0;
                        seen1 <= 0;
                        seen2 <= 0;
                        case (frame)
                            0, 1:       check_gain(frame, 16'h1000, 16'h1000, 1'b1);
                            2:          check_gain(frame, 16'h1200, 16'h1200, 1'b0);
                            3, 4:       check_gain(frame, 16'h1200, 16'h1200, 1'b1);
                            default:    check_gain(frame, 16'h13c0, 16'h1440, 1'b0);
                        endcase
                        frame = frame + 1;
                        n = 0;
                        if (frame == 6) begin
                            if (errors == 0) $display("AWB_EDGE_PASS frames=%0d checks=%0d", frame, checks);
                            else $display("AWB_EDGE_FAIL frames=%0d errors=%0d", frame, errors);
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
        #40_000_000;
        $display("AWB_EDGE_TIMEOUT frame=%0d errors=%0d state=%0d n=%0d valid=%0d ready=%0d sdone=%0d d=%0d%0d%0d",
                 frame, errors, state, n, in_valid, in_ready, stats_done, done0, done1, done2);
        $finish;
    end
endmodule
