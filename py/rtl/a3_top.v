`timescale 1ns/1ps
// 3A demonstration top: Bayer source -> AWB stats/ctrl/gain + AE histogram/ctrl.
// Sends a 24-byte telemetry packet over UART; no image output on this top.
module a3_top #(
    parameter integer W = 128,
    parameter integer H = 128,
    parameter BAYER_FILE = "bayer.mem",
    parameter POW_FILE   = "pow6_lut.mem",
    parameter LOG_FILE   = "log2_lut.mem",
    parameter EXP_FILE   = "exp2_lut.mem",
    parameter integer KEY_N = 20
)(
    input  wire       sys_clk,
    input  wire       sys_rst_n,
    input  wire       key0,
    output wire [3:0] led,
    output wire       uart_txd
);
    wire awb_en, ae_en;
    debounce_toggle #(.N(KEY_N)) u_key (
        .clk(sys_clk), .rst_n(sys_rst_n), .key_in(key0), .out(awb_en)
    );
    assign ae_en = awb_en;

    reg  [2:0] st;
    localparam IDLE = 3'd0, RUN = 3'd1, WAIT_FE = 3'd2, WAIT_STATS = 3'd3, CTRL = 3'd4, SEND = 3'd5;

    reg  src_start;
    reg  awb_start, ae_start;
    reg  awb_seen, ae_seen;
    reg  awb_cseen, ae_cseen;
    wire src_ready, src_valid, src_done, src_sof, src_eol;
    wire [15:0] src_data;
    wire [9:0] src_x;
    wire [8:0] src_y;
    reg  fe;
    reg  [7:0] gap;
    reg        tx_start;
    reg [7:0]  tx_byte;
    reg [4:0]  tsel;
    wire       tx_busy;
    reg [1:0]  tstate;
    reg        pkt_done;

    wire awb_ready, awb_busy, awb_done;
    wire [39:0] sum_r, sum_gr, sum_gb, sum_b;
    wire [23:0] cnt_r, cnt_gr, cnt_gb, cnt_b;
    wire [23:0] clip_r, clip_gr, clip_gb, clip_b;
    wire [63:0] sog_sum_r, sog_sum_gr, sog_sum_gb, sog_sum_b;
    wire [23:0] sog_cnt_r, sog_cnt_gr, sog_cnt_gb, sog_cnt_b;
    wire [15:0] wp_r, wp_gr, wp_gb, wp_b;

    wire ae_ready, ae_busy, ae_done;
    wire [39:0] ae_sum;
    wire [23:0] ae_count, ae_clip, ae_under;
    wire [15:0] p50, p99;

    wire awb_ctrl_done, ae_ctrl_done;
    wire [15:0] g_r, g_b, ae_gain;
    wire awb_gain_valid;
    wire [15:0] awb_gain_data;

    assign src_ready = (st == RUN) && awb_ready && ae_ready;
    wire pix_valid = src_valid && src_ready;

    bayer_source #(.W(W), .H(H), .FILE(BAYER_FILE)) u_src (
        .clk(sys_clk), .rst_n(sys_rst_n), .start(src_start), .ready(src_ready),
        .valid(src_valid), .data(src_data), .sof(src_sof), .eol(src_eol),
        .out_x(src_x), .out_y(src_y), .done(src_done)
    );

    awb_stats #(.W(W), .H(H), .POW_FILE(POW_FILE)) u_awb_stats (
        .clk(sys_clk), .rst_n(sys_rst_n),
        .in_valid(pix_valid), .in_data(src_data), .in_x(src_x), .in_y(src_y),
        .frame_end(fe), .in_ready(awb_ready), .busy(awb_busy),
        .sum_r(sum_r), .sum_gr(sum_gr), .sum_gb(sum_gb), .sum_b(sum_b),
        .cnt_r(cnt_r), .cnt_gr(cnt_gr), .cnt_gb(cnt_gb), .cnt_b(cnt_b),
        .clip_r(clip_r), .clip_gr(clip_gr), .clip_gb(clip_gb), .clip_b(clip_b),
        .sog_sum_r(sog_sum_r), .sog_sum_gr(sog_sum_gr), .sog_sum_gb(sog_sum_gb), .sog_sum_b(sog_sum_b),
        .sog_cnt_r(sog_cnt_r), .sog_cnt_gr(sog_cnt_gr), .sog_cnt_gb(sog_cnt_gb), .sog_cnt_b(sog_cnt_b),
        .wp_r(wp_r), .wp_gr(wp_gr), .wp_gb(wp_gb), .wp_b(wp_b),
        .done(awb_done)
    );

    awb_ctrl #(.LOG_LUT(LOG_FILE), .EXP_LUT(EXP_FILE)) u_awb_ctrl (
        .clk(sys_clk), .rst_n(sys_rst_n), .start(awb_start), .method(2'd2), .enable(awb_en),
        .sum_r(sum_r), .sum_gr(sum_gr), .sum_gb(sum_gb), .sum_b(sum_b),
        .cnt_r(cnt_r), .cnt_gr(cnt_gr), .cnt_gb(cnt_gb), .cnt_b(cnt_b),
        .sog_sum_r(sog_sum_r), .sog_sum_gr(sog_sum_gr), .sog_sum_gb(sog_sum_gb), .sog_sum_b(sog_sum_b),
        .sog_cnt_r(sog_cnt_r), .sog_cnt_gr(sog_cnt_gr), .sog_cnt_gb(sog_cnt_gb), .sog_cnt_b(sog_cnt_b),
        .wp_r(wp_r), .wp_gr(wp_gr), .wp_gb(wp_gb), .wp_b(wp_b),
        .gain_r_q12(g_r), .gain_b_q12(g_b), .done(awb_ctrl_done)
    );

    awb_gain u_awb_gain (
        .clk(sys_clk), .rst_n(sys_rst_n), .enable(awb_en),
        .in_valid(src_valid), .in_data(src_data), .in_x(src_x), .in_y(src_y),
        .gain_r_q12(g_r), .gain_b_q12(g_b),
        .out_valid(awb_gain_valid), .out_data(awb_gain_data), .out_x(), .out_y()
    );

    ae_hist u_ae_hist (
        .clk(sys_clk), .rst_n(sys_rst_n), .in_valid(pix_valid), .in_data(src_data),
        .frame_end(fe), .in_ready(ae_ready), .busy(ae_busy),
        .sum(ae_sum), .count(ae_count), .clip_cnt(ae_clip), .under_cnt(ae_under),
        .p50_q16(p50), .p99_q16(p99), .done(ae_done)
    );

    ae_ctrl_v2 #(.LOG_LUT(LOG_FILE), .EXP_LUT(EXP_FILE)) u_ae_ctrl (
        .clk(sys_clk), .rst_n(sys_rst_n), .start(ae_start), .enable(ae_en), .mode(2'd2),
        .target(16'h7333), .sum(ae_sum), .count(ae_count), .p50_q16(p50), .p99_q16(p99),
        .clip_cnt(ae_clip), .gain_q12(ae_gain), .done(ae_ctrl_done), .converged()
    );

    reg [31:0] chk;
    always @(posedge sys_clk or negedge sys_rst_n) begin
        if (!sys_rst_n) chk <= 0;
        else if (st == IDLE) chk <= 0;
        else if (awb_gain_valid) chk <= chk + awb_gain_data;
    end

    reg [15:0] frame_id;
    reg [15:0] g_r_l, g_b_l, ae_g_l;
    reg [31:0] sum_l, chk_l;
    reg [15:0] p50_l, p99_l;
    reg [15:0] clip_l;

    always @(posedge sys_clk or negedge sys_rst_n) begin
        if (!sys_rst_n) begin
            st <= IDLE; src_start <= 0; fe <= 0; gap <= 0;
            awb_start <= 0; ae_start <= 0;
            awb_seen <= 0; ae_seen <= 0; awb_cseen <= 0; ae_cseen <= 0;
            frame_id <= 0; g_r_l <= 0; g_b_l <= 0; ae_g_l <= 0;
            sum_l <= 0; chk_l <= 0; p50_l <= 0; p99_l <= 0; clip_l <= 0;
        end else begin
            src_start <= 0;
            fe <= 0;
            awb_start <= 0;
            ae_start <= 0;
            case (st)
                IDLE: begin
                    src_start <= 1;
                    gap <= 0;
                    st <= RUN;
                end
                RUN: begin
                    if (src_done) begin
                        gap <= 0;
                        st <= WAIT_FE;
                    end
                end
                WAIT_FE: begin
                    gap <= gap + 1;
                    if ((gap > 4) && awb_ready && ae_ready) begin
                        fe <= 1;
                        st <= WAIT_STATS;
                    end
                end
                WAIT_STATS: begin
                    if (awb_done) awb_seen <= 1;
                    if (ae_done) ae_seen <= 1;
                    if ((awb_seen || awb_done) && (ae_seen || ae_done)) begin
                        awb_start <= 1;
                        ae_start <= 1;
                        awb_seen <= 0;
                        ae_seen <= 0;
                        awb_cseen <= 0;
                        ae_cseen <= 0;
                        st <= CTRL;
                    end
                end
                CTRL: begin
                    if (awb_ctrl_done) awb_cseen <= 1;
                    if (ae_ctrl_done) ae_cseen <= 1;
                    if ((awb_cseen || awb_ctrl_done) && (ae_cseen || ae_ctrl_done)) begin
                        g_r_l <= g_r;
                        g_b_l <= g_b;
                        ae_g_l <= ae_gain;
                        sum_l <= ae_sum[31:0];
                        p50_l <= p50;
                        p99_l <= p99;
                        clip_l <= ae_clip[15:0];
                        chk_l <= chk;
                        awb_cseen <= 0;
                        ae_cseen <= 0;
                        st <= SEND;
                    end
                end
                SEND: begin
                    if (pkt_done) begin
                        frame_id <= frame_id + 1;
                        st <= IDLE;
                    end
                end
            endcase
        end
    end

    // telemetry: A5 5B + frame + gR + gB + ae_gain + sum32 + p50 + p99 + clip16 + chk32
    uart_tx #(.CLK_HZ(50_000_000), .BAUD(115200)) u_uart (
        .clk(sys_clk), .rst_n(sys_rst_n), .start(tx_start), .data(tx_byte),
        .tx(uart_txd), .busy(tx_busy)
    );

    function [7:0] pkt_byte;
        input [4:0] idx;
        begin
            case (idx)
                5'd0: pkt_byte = 8'hA5;
                5'd1: pkt_byte = 8'h5B;
                5'd2: pkt_byte = frame_id[15:8];
                5'd3: pkt_byte = frame_id[7:0];
                5'd4: pkt_byte = g_r_l[15:8];
                5'd5: pkt_byte = g_r_l[7:0];
                5'd6: pkt_byte = g_b_l[15:8];
                5'd7: pkt_byte = g_b_l[7:0];
                5'd8: pkt_byte = ae_g_l[15:8];
                5'd9: pkt_byte = ae_g_l[7:0];
                5'd10: pkt_byte = sum_l[31:24];
                5'd11: pkt_byte = sum_l[23:16];
                5'd12: pkt_byte = sum_l[15:8];
                5'd13: pkt_byte = sum_l[7:0];
                5'd14: pkt_byte = p50_l[15:8];
                5'd15: pkt_byte = p50_l[7:0];
                5'd16: pkt_byte = p99_l[15:8];
                5'd17: pkt_byte = p99_l[7:0];
                5'd18: pkt_byte = clip_l[15:8];
                5'd19: pkt_byte = clip_l[7:0];
                5'd20: pkt_byte = chk_l[31:24];
                5'd21: pkt_byte = chk_l[23:16];
                5'd22: pkt_byte = chk_l[15:8];
                5'd23: pkt_byte = chk_l[7:0];
                default: pkt_byte = 8'h00;
            endcase
        end
    endfunction

    always @(posedge sys_clk or negedge sys_rst_n) begin
        if (!sys_rst_n) begin
            tstate <= 0; tsel <= 0; tx_start <= 0; tx_byte <= 0;
        end else begin
            tx_start <= 0;
            case (tstate)
                2'd0: begin
                    pkt_done <= 0;
                    if (st == SEND) begin
                        tsel <= 0;
                        tstate <= 1;
                    end
                end
                2'd1: begin
                    if (!tx_busy) begin
                        tx_byte <= pkt_byte(tsel);
                        tx_start <= 1;
                        tstate <= 2;
                    end
                end
                2'd2: if (tx_busy) tstate <= 3;
                2'd3: begin
                    if (!tx_busy) begin
                        if (tsel == 5'd23) begin
                            pkt_done <= 1;
                            tstate <= 0;
                        end else begin
                            tsel <= tsel + 1;
                            tstate <= 1;
                        end
                    end
                end
            endcase
        end
    end

    reg [24:0] hb;
    always @(posedge sys_clk or negedge sys_rst_n) begin
        if (!sys_rst_n) hb <= 0;
        else hb <= hb + 1;
    end

    assign led[0] = hb[24];
    assign led[1] = awb_en;
    assign led[2] = awb_ctrl_done;
    assign led[3] = tx_busy;
endmodule
