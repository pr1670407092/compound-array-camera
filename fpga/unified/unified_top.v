`timescale 1ns/1ps
// Unified 2-lane 512x256 link:
// Bayer source -> AE gain -> BPC -> NUC -> TAP1(3A stats) -> AWB gain
// -> vignette -> photometric -> ping-pong stitch.
// Lane L/R alternate into the TAP1 statistics after per-lane photometric
// pre-correction; both lanes share the AWB/AE gains.
module unified_top #(
    parameter integer W = 512,
    parameter integer H = 256,
    parameter integer OVERLAP = 64,
    parameter L_FILE = "laneL.mem",
    parameter R_FILE = "laneR.mem",
    parameter DL_FILE = "deadL.mem",
    parameter DR_FILE = "deadR.mem",
    parameter LB_FILE = "nucbL.mem",
    parameter LG_FILE = "nucgL.mem",
    parameter RB_FILE = "nucbR.mem",
    parameter RG_FILE = "nucgR.mem",
    parameter VL_FILE = "vmapL.mem",
    parameter VR_FILE = "vmapR.mem",
    parameter integer PG_L = 4096,
    parameter integer PO_L = 0,
    parameter integer PG_R = 4096,
    parameter integer PO_R = 0,
    parameter WGT_FILE = "feather_w.mem",
    parameter POW_FILE = "pow6_lut.mem",
    parameter LOG_FILE = "log2_lut.mem",
    parameter EXP_FILE = "exp2_lut.mem"
)(
    input  wire        clk,
    input  wire        rst_n,
    output wire        out_valid,
    output wire [15:0] out_data,
    output wire [9:0]  out_x,
    output wire [8:0]  out_y,
    output reg         frame_end,
    output wire [15:0] g_r_mon,
    output wire [15:0] g_b_mon,
    output wire [15:0] ae_gain_mon,
    output wire [15:0] fv_mon
);
    reg [2:0] state;
    reg       l_start, r_start;
    reg       fe;
    reg [5:0] gap;
    reg [15:0] g_r, g_b, ae_gain;
    reg        awb_seen, ae_seen, awb_start, ae_start, awb_cseen, ae_cseen;

    wire l_src_valid, r_src_valid;
    wire [15:0] l_src_data, r_src_data;
    wire l_sof, l_eol, r_sof, r_eol, l_done, r_done;
    wire [9:0] l_src_x, r_src_x;
    wire [8:0] l_src_y, r_src_y;

    wire awb_ready, awb_busy;
    wire ae_ready, ae_busy;
    wire stats_ready = awb_ready && ae_ready;
    wire fifo_ready;
    wire l_gate_valid = l_src_valid && fifo_ready;
    wire r_gate_valid = r_src_valid && fifo_ready;

    bayer_source #(.W(W), .H(H), .FILE(L_FILE)) u_lsrc (
        .clk(clk), .rst_n(rst_n), .start(l_start), .ready(fifo_ready),
        .valid(l_src_valid), .data(l_src_data), .sof(l_sof), .eol(l_eol),
        .out_x(l_src_x), .out_y(l_src_y), .done(l_done)
    );
    bayer_source #(.W(W), .H(H), .FILE(R_FILE)) u_rsrc (
        .clk(clk), .rst_n(rst_n), .start(r_start), .ready(fifo_ready),
        .valid(r_src_valid), .data(r_src_data), .sof(r_sof), .eol(r_eol),
        .out_x(r_src_x), .out_y(r_src_y), .done(r_done)
    );

    // AE digital gain before TAP0.
    wire l_exp_valid, r_exp_valid;
    wire [15:0] l_exp_data, r_exp_data;
    wire l_exp_sof, l_exp_eol, r_exp_sof, r_exp_eol;
    sim_exposure u_lexp (
        .clk(clk), .rst_n(rst_n), .in_valid(l_gate_valid), .in_data(l_src_data),
        .in_sof(l_sof), .in_eol(l_eol), .gain_q12(ae_gain),
        .out_valid(l_exp_valid), .out_data(l_exp_data), .out_sof(l_exp_sof), .out_eol(l_exp_eol)
    );
    sim_exposure u_rexp (
        .clk(clk), .rst_n(rst_n), .in_valid(r_gate_valid), .in_data(r_src_data),
        .in_sof(r_sof), .in_eol(r_eol), .gain_q12(ae_gain),
        .out_valid(r_exp_valid), .out_data(r_exp_data), .out_sof(r_exp_sof), .out_eol(r_exp_eol)
    );

    wire l_bpc_valid, r_bpc_valid;
    wire [15:0] l_bpc_data, r_bpc_data;
    wire [9:0] l_bpc_x, r_bpc_x;
    wire [8:0] l_bpc_y, r_bpc_y;
    bad_pixel_correct #(.W(W), .H(H), .DEAD_FILE(DL_FILE)) u_lbpc (
        .clk(clk), .rst_n(rst_n), .in_valid(l_exp_valid), .in_data(l_exp_data),
        .in_sof(l_exp_sof), .in_eol(l_exp_eol),
        .out_valid(l_bpc_valid), .out_data(l_bpc_data), .out_x(l_bpc_x), .out_y(l_bpc_y)
    );
    bad_pixel_correct #(.W(W), .H(H), .DEAD_FILE(DR_FILE)) u_rbpc (
        .clk(clk), .rst_n(rst_n), .in_valid(r_exp_valid), .in_data(r_exp_data),
        .in_sof(r_exp_sof), .in_eol(r_exp_eol),
        .out_valid(r_bpc_valid), .out_data(r_bpc_data), .out_x(r_bpc_x), .out_y(r_bpc_y)
    );

    wire l_nuc_valid, r_nuc_valid;
    wire [15:0] l_nuc_data, r_nuc_data;
    wire [9:0] l_nuc_x, r_nuc_x;
    wire [8:0] l_nuc_y, r_nuc_y;

    column_nuc #(.W(W), .B_FILE(LB_FILE), .G_FILE(LG_FILE)) u_lnuc (
        .clk(clk), .rst_n(rst_n), .in_valid(l_bpc_valid), .in_data(l_bpc_data),
        .in_x(l_bpc_x), .in_y(l_bpc_y),
        .out_valid(l_nuc_valid), .out_data(l_nuc_data), .out_x(l_nuc_x), .out_y(l_nuc_y)
    );
    column_nuc #(.W(W), .B_FILE(RB_FILE), .G_FILE(RG_FILE)) u_rnuc (
        .clk(clk), .rst_n(rst_n), .in_valid(r_bpc_valid), .in_data(r_bpc_data),
        .in_x(r_bpc_x), .in_y(r_bpc_y),
        .out_valid(r_nuc_valid), .out_data(r_nuc_data), .out_x(r_nuc_x), .out_y(r_nuc_y)
    );


    // TAP1 side FIFO: the stats engine consumes 1 pixel / 2 cycles, so
    // `fifo_ready` throttles the source to the same average rate.  The
    // sampler alternates lane L/R every two accepted pixels (two-pixel groups
    // keep both column parities in each lane, so the four Bayer phases stay
    // balanced) and applies the same per-lane photometric pre-correction as
    // the main path.
    reg  [1:0] samp_cnt;
    wire samp_lane = samp_cnt[1];
    wire samp_valid = l_nuc_valid && r_nuc_valid;

    wire        sph_l_valid, sph_r_valid;
    wire [15:0] sph_l_data, sph_r_data;
    wire [9:0]  sph_l_x, sph_r_x;
    wire [8:0]  sph_l_y, sph_r_y;

    photometric_correct #(.W(W), .GAIN_Q12(PG_L), .OFFSET(PO_L)) u_stats_ph_l (
        .clk(clk), .rst_n(rst_n),
        .in_valid(samp_valid && !samp_lane), .in_data(l_nuc_data),
        .in_x(l_nuc_x), .in_y(l_nuc_y),
        .out_valid(sph_l_valid), .out_data(sph_l_data), .out_x(sph_l_x), .out_y(sph_l_y)
    );
    photometric_correct #(.W(W), .GAIN_Q12(PG_R), .OFFSET(PO_R)) u_stats_ph_r (
        .clk(clk), .rst_n(rst_n),
        .in_valid(samp_valid && samp_lane), .in_data(r_nuc_data),
        .in_x(r_nuc_x), .in_y(r_nuc_y),
        .out_valid(sph_r_valid), .out_data(sph_r_data), .out_x(sph_r_x), .out_y(sph_r_y)
    );

    wire        fifo_wr = sph_l_valid | sph_r_valid;
    wire [15:0] fifo_wr_data = sph_l_valid ? sph_l_data : sph_r_data;
    wire [9:0]  fifo_wr_x    = sph_l_valid ? sph_l_x : sph_r_x;
    wire [8:0]  fifo_wr_y    = sph_l_valid ? sph_l_y : sph_r_y;
    wire        fifo_rd;
    wire        fifo_empty, fifo_full;
    wire [15:0] fifo_data;
    wire [9:0]  fifo_x;
    wire [8:0]  fifo_y;
    wire        fifo_sof, fifo_eol;
    stats_fifo #(.DEPTH(64)) u_stats_fifo (
        .clk(clk), .rst_n(rst_n),
        .wr_en(fifo_wr), .din_data(fifo_wr_data), .din_x(fifo_wr_x), .din_y(fifo_wr_y),
        .din_sof(1'b0), .din_eol(1'b0),
        .rd_en(fifo_rd), .dout_data(fifo_data), .dout_x(fifo_x), .dout_y(fifo_y),
        .dout_sof(fifo_sof), .dout_eol(fifo_eol),
        .empty(fifo_empty), .ready(fifo_ready), .full(fifo_full)
    );

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) samp_cnt <= 0;
        else if (samp_valid) samp_cnt <= samp_cnt + 1;
    end
    assign fifo_rd = !fifo_empty && awb_ready && ae_ready;

    // TAP1: 3A statistics (L/R interleaved after photometric pre-correction).
    wire [39:0] sum_r, sum_gr, sum_gb, sum_b;
    wire [23:0] cnt_r, cnt_gr, cnt_gb, cnt_b;
    wire [23:0] clip_r, clip_gr, clip_gb, clip_b;
    wire [63:0] sog_sum_r, sog_sum_gr, sog_sum_gb, sog_sum_b;
    wire [23:0] sog_cnt_r, sog_cnt_gr, sog_cnt_gb, sog_cnt_b;
    wire [15:0] wp_r, wp_gr, wp_gb, wp_b;
    wire awb_done;
    awb_stats #(.W(W), .H(H), .POW_FILE(POW_FILE)) u_awb_stats (
        .clk(clk), .rst_n(rst_n),
        .in_valid(fifo_rd), .in_data(fifo_data), .in_x(fifo_x), .in_y(fifo_y),
        .frame_end(fe), .in_ready(awb_ready), .busy(awb_busy),
        .sum_r(sum_r), .sum_gr(sum_gr), .sum_gb(sum_gb), .sum_b(sum_b),
        .cnt_r(cnt_r), .cnt_gr(cnt_gr), .cnt_gb(cnt_gb), .cnt_b(cnt_b),
        .clip_r(clip_r), .clip_gr(clip_gr), .clip_gb(clip_gb), .clip_b(clip_b),
        .sog_sum_r(sog_sum_r), .sog_sum_gr(sog_sum_gr), .sog_sum_gb(sog_sum_gb), .sog_sum_b(sog_sum_b),
        .sog_cnt_r(sog_cnt_r), .sog_cnt_gr(sog_cnt_gr), .sog_cnt_gb(sog_cnt_gb), .sog_cnt_b(sog_cnt_b),
        .wp_r(wp_r), .wp_gr(wp_gr), .wp_gb(wp_gb), .wp_b(wp_b), .done(awb_done)
    );

    wire ae_hist_done;
    wire [39:0] ae_sum;
    wire [23:0] ae_count, ae_clip, ae_under;
    wire [15:0] ae_p50, ae_p99;
    ae_hist u_ae_hist (
        .clk(clk), .rst_n(rst_n), .in_valid(fifo_rd), .in_data(fifo_data),
        .frame_end(fe), .in_ready(ae_ready), .busy(ae_busy),
        .sum(ae_sum), .count(ae_count), .clip_cnt(ae_clip), .under_cnt(ae_under),
        .p50_q16(ae_p50), .p99_q16(ae_p99), .done(ae_hist_done)
    );

    // 2x2 luma prefilter between the NUC tap and the FV core (S1-AF-02).
    // The tap is 511x255, so the prefilter emits 255x127 and af_fv's win3x3
    // 254x126; ROI is the largest centred square.
    wire        af_pre_valid;
    wire [15:0] af_pre_data;
    wire        af_pre_sof, af_pre_eol;
    af_luma2x2 #(.W(W), .EOL_AT(W - 2)) u_af_pre (
        .clk(clk), .rst_n(rst_n),
        .in_valid(l_nuc_valid), .in_data(l_nuc_data),
        .in_sof(l_nuc_valid && (l_nuc_x == 0) && (l_nuc_y == 0)),
        .in_eol(l_nuc_valid && (l_nuc_x >= W - 2)),
        .out_valid(af_pre_valid), .out_data(af_pre_data),
        .out_sof(af_pre_sof), .out_eol(af_pre_eol)
    );

    wire [55:0] af_sum_fv;
    wire [39:0] af_sum_y;
    wire signed [39:0] af_sum_lap;
    wire [23:0] af_count;
    wire af_done;
    af_fv #(.W(W), .H(H)) u_af (
        .clk(clk), .rst_n(rst_n), .in_valid(af_pre_valid), .in_data(af_pre_data),
        .in_sof(af_pre_sof), .in_eol(af_pre_eol),
        .metric(2'd0), .roi_x0(10'd64), .roi_y0(9'd0), .roi_w(10'd126), .roi_h(9'd126),
        .frame_end(fe), .sum_fv(af_sum_fv), .sum_y(af_sum_y), .sum_lap(af_sum_lap),
        .count(af_count), .done(af_done)
    );

    wire [15:0] g_r_new, g_b_new;
    wire awb_ctrl_done_w;
    awb_ctrl #(.LOG_LUT(LOG_FILE), .EXP_LUT(EXP_FILE)) u_awb_ctrl (
        .clk(clk), .rst_n(rst_n), .start(awb_start), .method(2'd2), .enable(1'b1),
        .sum_r(sum_r), .sum_gr(sum_gr), .sum_gb(sum_gb), .sum_b(sum_b),
        .cnt_r(cnt_r), .cnt_gr(cnt_gr), .cnt_gb(cnt_gb), .cnt_b(cnt_b),
        .sog_sum_r(sog_sum_r), .sog_sum_gr(sog_sum_gr), .sog_sum_gb(sog_sum_gb), .sog_sum_b(sog_sum_b),
        .sog_cnt_r(sog_cnt_r), .sog_cnt_gr(sog_cnt_gr), .sog_cnt_gb(sog_cnt_gb), .sog_cnt_b(sog_cnt_b),
        .wp_r(wp_r), .wp_gr(wp_gr), .wp_gb(wp_gb), .wp_b(wp_b),
        .gain_r_q12(g_r_new), .gain_b_q12(g_b_new), .done(awb_ctrl_done_w)
    );

    wire [15:0] ae_ctrl_gain;
    wire ae_ctrl_done;
    ae_ctrl_m1 u_ae_ctrl (
        .clk(clk), .rst_n(rst_n), .start(ae_start), .enable(1'b1),
        .sum(ae_sum), .count(ae_count), .target(16'h7333),
        .gain_q12(ae_ctrl_gain), .done(ae_ctrl_done)
    );

    // AWB gain at TAP1, then vignette/photometric.
    wire l_awb_valid, r_awb_valid;
    wire [15:0] l_awb_data, r_awb_data;
    wire [9:0] l_awb_x, r_awb_x;
    wire [8:0] l_awb_y, r_awb_y;
    awb_gain u_lawb (
        .clk(clk), .rst_n(rst_n), .enable(1'b1),
        .in_valid(l_nuc_valid), .in_data(l_nuc_data), .in_x(l_nuc_x), .in_y(l_nuc_y),
        .gain_r_q12(g_r), .gain_b_q12(g_b),
        .out_valid(l_awb_valid), .out_data(l_awb_data), .out_x(l_awb_x), .out_y(l_awb_y)
    );
    awb_gain u_rawb (
        .clk(clk), .rst_n(rst_n), .enable(1'b1),
        .in_valid(r_nuc_valid), .in_data(r_nuc_data), .in_x(r_nuc_x), .in_y(r_nuc_y),
        .gain_r_q12(g_r), .gain_b_q12(g_b),
        .out_valid(r_awb_valid), .out_data(r_awb_data), .out_x(r_awb_x), .out_y(r_awb_y)
    );

    wire l_vig_valid, r_vig_valid;
    wire [15:0] l_vig_data, r_vig_data;
    wire [9:0] l_vig_x, r_vig_x;
    wire [8:0] l_vig_y, r_vig_y;
    vignette_correct #(.W(W), .H(H), .V_FILE(VL_FILE)) u_lvig (
        .clk(clk), .rst_n(rst_n), .in_valid(l_awb_valid), .in_data(l_awb_data),
        .in_x(l_awb_x), .in_y(l_awb_y),
        .out_valid(l_vig_valid), .out_data(l_vig_data), .out_x(l_vig_x), .out_y(l_vig_y)
    );
    vignette_correct #(.W(W), .H(H), .V_FILE(VR_FILE)) u_rvig (
        .clk(clk), .rst_n(rst_n), .in_valid(r_awb_valid), .in_data(r_awb_data),
        .in_x(r_awb_x), .in_y(r_awb_y),
        .out_valid(r_vig_valid), .out_data(r_vig_data), .out_x(r_vig_x), .out_y(r_vig_y)
    );

    wire l_ph_valid, r_ph_valid;
    wire [15:0] l_ph_data, r_ph_data;
    wire [9:0] l_ph_x, r_ph_x;
    wire [8:0] l_ph_y, r_ph_y;
    photometric_correct #(.W(W), .GAIN_Q12(PG_L), .OFFSET(PO_L)) u_lph (
        .clk(clk), .rst_n(rst_n), .in_valid(l_vig_valid), .in_data(l_vig_data),
        .in_x(l_vig_x), .in_y(l_vig_y),
        .out_valid(l_ph_valid), .out_data(l_ph_data), .out_x(l_ph_x), .out_y(l_ph_y)
    );
    photometric_correct #(.W(W), .GAIN_Q12(PG_R), .OFFSET(PO_R)) u_rph (
        .clk(clk), .rst_n(rst_n), .in_valid(r_vig_valid), .in_data(r_vig_data),
        .in_x(r_vig_x), .in_y(r_vig_y),
        .out_valid(r_ph_valid), .out_data(r_ph_data), .out_x(r_ph_x), .out_y(r_ph_y)
    );

    wire row_done;
    stitch_rowbuf_pp #(.W(W), .OVERLAP(OVERLAP), .EDGE_REPLICATE(1), .WGT_FILE(WGT_FILE)) u_stitch (
        .clk(clk), .rst_n(rst_n), .run(1'b1), .y(l_ph_y),
        .l_valid(l_ph_valid), .l_data(l_ph_data), .l_x(l_ph_x),
        .r_valid(r_ph_valid), .r_data(r_ph_data), .r_x(r_ph_x),
        .out_valid(out_valid), .out_data(out_data), .out_x(out_x), .out_y(out_y),
        .row_done(row_done)
    );

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) frame_end <= 0;
        else begin
            frame_end <= 0;
            if (row_done && (out_y >= H - 2)) frame_end <= 1;
        end
    end

    assign g_r_mon = g_r;
    assign g_b_mon = g_b;
    assign ae_gain_mon = ae_gain;
    assign fv_mon = af_sum_fv[47:32];

    // Frame/control FSM.
    localparam IDLE = 3'd0, RUN = 3'd1, WAIT_FE = 3'd2, WAIT_STATS = 3'd3, CTRL = 3'd4;
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state <= IDLE; l_start <= 0; r_start <= 0; fe <= 0; gap <= 0;
            g_r <= 16'h1000; g_b <= 16'h1000; ae_gain <= 16'h1000;
            awb_seen <= 0; ae_seen <= 0; awb_start <= 0; ae_start <= 0; awb_cseen <= 0; ae_cseen <= 0;
        end else begin
            fe <= 0;
            case (state)
                IDLE: if (stats_ready && fifo_ready) begin
                    l_start <= 1; r_start <= 1; gap <= 0;
                    awb_seen <= 0; ae_seen <= 0; awb_start <= 0; ae_start <= 0; awb_cseen <= 0; ae_cseen <= 0;
                    state <= RUN;
                end
                RUN: begin
                    l_start <= 0; r_start <= 0;
                    if (l_done && r_done) state <= WAIT_FE;
                end
                WAIT_FE: begin
                    gap <= gap + 1;
                    if ((gap > 32) && stats_ready && fifo_empty) begin
                        fe <= 1;
                        state <= WAIT_STATS;
                    end
                end
                WAIT_STATS: begin
                    if (awb_done) awb_seen <= 1;
                    if (ae_hist_done) ae_seen <= 1;
                    if ((awb_seen || awb_done) && (ae_seen || ae_hist_done)) begin
                        awb_start <= 1;
                        ae_start <= 1;
                        state <= CTRL;
                    end
                end
                CTRL: begin
                    awb_start <= 0; ae_start <= 0;
                    if (awb_ctrl_done_w) awb_cseen <= 1;
                    if (ae_ctrl_done) ae_cseen <= 1;
                    if (awb_ctrl_done_w) begin
                        g_r <= g_r_new;
                        g_b <= g_b_new;
                    end
                    if (ae_ctrl_done) ae_gain <= ae_ctrl_gain;
                    if ((awb_cseen || awb_ctrl_done_w) && (ae_cseen || ae_ctrl_done)) begin
                        awb_cseen <= 0; ae_cseen <= 0;
                        state <= IDLE;
                    end
                end
                default: state <= IDLE;
            endcase
        end
    end
endmodule
