`timescale 1ns/1ps
// 4-lane 2x2 demo: top pair runs first, bottom pair runs after the top-frame
// 3A update. Top overlap is buffered, then vertically blended to 960x448.
module quad_top #(
    parameter integer W = 512,
    parameter integer H = 256,
    parameter integer OVERLAP = 64,
    parameter integer VOVER = 62,
    parameter L_FILE = "laneL.mem",
    parameter R_FILE = "laneR.mem",
    parameter BL_FILE = "laneL.mem",
    parameter BR_FILE = "laneR.mem",
    parameter DL_FILE = "deadL.mem",
    parameter DR_FILE = "deadR.mem",
    parameter LB_FILE = "nucbL.mem",
    parameter LG_FILE = "nucgL.mem",
    parameter RB_FILE = "nucbR.mem",
    parameter RG_FILE = "nucgR.mem",
    parameter VL_FILE = "vmapL.mem",
    parameter VR_FILE = "vmapR.mem",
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
    output wire        frame_end,
    output wire [15:0] g_r_mon,
    output wire [15:0] g_b_mon,
    output wire [15:0] ae_gain_mon,
    output wire [15:0] fv_mon
);
    reg [15:0] g_r, g_b, ae_gain;              // gains used by the current frame
    reg [15:0] g_r_pend, g_b_pend, ae_pend;    // gains computed from this frame, used next
    reg [2:0] state;
    reg fe, awb_start, ae_start;
    reg [5:0] gap;
    reg awb_seen, ae_seen;

    // Top pair.
    wire t0_done, t1_done;
    wire t0_nv, t1_nv;
    wire [15:0] t0_nd, t1_nd;
    wire [9:0] t0_nx, t1_nx;
    wire [8:0] t0_ny, t1_ny;
    wire [15:0] t0_od, t1_od;
    wire [9:0] t0_ox, t1_ox;
    wire [8:0] t0_oy, t1_oy;
    wire t0_ov, t1_ov;

    // Bottom pair.
    wire b0_done, b1_done;
    wire b0_ov, b1_ov;
    wire [15:0] b0_od, b1_od;
    wire [9:0] b0_ox, b1_ox;
    wire [8:0] b0_oy, b1_oy;

    wire fifo_ready;
    reg t_start, b_start;
    // The source presents at most one pixel every three clocks, so a 512-wide
    // lane row takes ~1533 clk: slower than the 960-clk serial stitch output.
    wire top_valid, bot_valid;
    wire [15:0] top_data, bot_data;
    wire [9:0] top_x, bot_x;
    wire [8:0] top_y, bot_y;

    quad_lane #(.W(W), .H(H), .SRC_FILE(L_FILE), .DEAD_FILE(DL_FILE), .NB_FILE(LB_FILE), .NG_FILE(LG_FILE), .VMAP_FILE(VL_FILE)) u_t0 (
        .clk(clk), .rst_n(rst_n), .start(t_start), .ready(fifo_ready),
        .ae_gain(ae_gain), .gain_r(g_r), .gain_b(g_b), .done(t0_done),
        .nuc_valid(t0_nv), .nuc_data(t0_nd), .nuc_x(t0_nx), .nuc_y(t0_ny),
        .out_valid(t0_ov), .out_data(t0_od), .out_x(t0_ox), .out_y(t0_oy)
    );
    quad_lane #(.W(W), .H(H), .SRC_FILE(R_FILE), .DEAD_FILE(DR_FILE), .NB_FILE(RB_FILE), .NG_FILE(RG_FILE), .VMAP_FILE(VR_FILE)) u_t1 (
        .clk(clk), .rst_n(rst_n), .start(t_start), .ready(fifo_ready),
        .ae_gain(ae_gain), .gain_r(g_r), .gain_b(g_b), .done(t1_done),
        .nuc_valid(t1_nv), .nuc_data(t1_nd), .nuc_x(t1_nx), .nuc_y(t1_ny),
        .out_valid(t1_ov), .out_data(t1_od), .out_x(t1_ox), .out_y(t1_oy)
    );
    quad_lane #(.W(W), .H(H), .SRC_FILE(BL_FILE), .DEAD_FILE(DL_FILE), .NB_FILE(LB_FILE), .NG_FILE(LG_FILE), .VMAP_FILE(VL_FILE)) u_b0 (
        .clk(clk), .rst_n(rst_n), .start(b_start), .ready(1'b1),
        .ae_gain(ae_gain), .gain_r(g_r), .gain_b(g_b), .done(b0_done),
        .nuc_valid(), .nuc_data(), .nuc_x(), .nuc_y(),
        .out_valid(b0_ov), .out_data(b0_od), .out_x(b0_ox), .out_y(b0_oy)
    );
    quad_lane #(.W(W), .H(H), .SRC_FILE(BR_FILE), .DEAD_FILE(DR_FILE), .NB_FILE(RB_FILE), .NG_FILE(RG_FILE), .VMAP_FILE(VR_FILE)) u_b1 (
        .clk(clk), .rst_n(rst_n), .start(b_start), .ready(1'b1),
        .ae_gain(ae_gain), .gain_r(g_r), .gain_b(g_b), .done(b1_done),
        .nuc_valid(), .nuc_data(), .nuc_x(), .nuc_y(),
        .out_valid(b1_ov), .out_data(b1_od), .out_x(b1_ox), .out_y(b1_oy)
    );

    // Horizontal stitches, 960 wide each.
    stitch_rowbuf_pp #(.W(W), .OVERLAP(OVERLAP), .EDGE_REPLICATE(1), .WGT_FILE(WGT_FILE)) u_top_h (
        .clk(clk), .rst_n(rst_n), .run(1'b1), .y(t0_oy),
        .l_valid(t0_ov), .l_data(t0_od), .l_x(t0_ox),
        .r_valid(t1_ov), .r_data(t1_od), .r_x(t1_ox),
        .out_valid(top_valid), .out_data(top_data), .out_x(top_x), .out_y(top_y),
        .row_done()
    );
    stitch_rowbuf_pp #(.W(W), .OVERLAP(OVERLAP), .EDGE_REPLICATE(1), .WGT_FILE(WGT_FILE)) u_bot_h (
        .clk(clk), .rst_n(rst_n), .run(1'b1), .y(b0_oy),
        .l_valid(b0_ov), .l_data(b0_od), .l_x(b0_ox),
        .r_valid(b1_ov), .r_data(b1_od), .r_x(b1_ox),
        .out_valid(bot_valid), .out_data(bot_data), .out_x(bot_x), .out_y(bot_y),
        .row_done()
    );

    wire vert_fe;
    vertical_stitch_pp #(.W(2*W-OVERLAP), .HTOP(H-1), .VOVER(VOVER)) u_vert (
        .clk(clk), .rst_n(rst_n),
        .top_valid(top_valid), .top_data(top_data), .top_x(top_x), .top_y(top_y),
        .bot_valid(bot_valid), .bot_data(bot_data), .bot_x(bot_x), .bot_y(bot_y),
        .out_valid(out_valid), .out_data(out_data), .out_x(out_x), .out_y(out_y),
        .frame_end(vert_fe)
    );
    assign frame_end = vert_fe;

    // TAP1 stats from top-left lane.
    wire [39:0] sum_r, sum_gr, sum_gb, sum_b;
    wire [23:0] cnt_r, cnt_gr, cnt_gb, cnt_b;
    wire [23:0] clip_r, clip_gr, clip_gb, clip_b;
    wire [63:0] sog_sum_r, sog_sum_gr, sog_sum_gb, sog_sum_b;
    wire [23:0] sog_cnt_r, sog_cnt_gr, sog_cnt_gb, sog_cnt_b;
    wire [15:0] wp_r, wp_gr, wp_gb, wp_b;
    wire awb_ready, ae_ready, awb_done, ae_done;
    wire [39:0] ae_sum;
    wire [23:0] ae_count, ae_clip, ae_under;
    wire [15:0] ae_p50, ae_p99;

    wire fifo_rd, fifo_empty, fifo_full;
    wire [15:0] fifo_data;
    wire [9:0] fifo_x;
    wire [8:0] fifo_y;
    wire fifo_sof, fifo_eol;
    stats_fifo #(.DEPTH(64)) u_fifo (
        .clk(clk), .rst_n(rst_n),
        .wr_en(t0_nv), .din_data(t0_nd), .din_x(t0_nx), .din_y(t0_ny),
        .din_sof(1'b0), .din_eol(1'b0),
        .rd_en(fifo_rd), .dout_data(fifo_data), .dout_x(fifo_x), .dout_y(fifo_y),
        .dout_sof(fifo_sof), .dout_eol(fifo_eol),
        .empty(fifo_empty), .ready(fifo_ready), .full(fifo_full)
    );
    assign fifo_rd = !fifo_empty && awb_ready && ae_ready;

    awb_stats #(.W(W), .H(H), .POW_FILE(POW_FILE)) u_awb_stats (
        .clk(clk), .rst_n(rst_n), .in_valid(fifo_rd), .in_data(fifo_data),
        .in_x(fifo_x), .in_y(fifo_y), .frame_end(fe), .in_ready(awb_ready), .busy(),
        .sum_r(sum_r), .sum_gr(sum_gr), .sum_gb(sum_gb), .sum_b(sum_b),
        .cnt_r(cnt_r), .cnt_gr(cnt_gr), .cnt_gb(cnt_gb), .cnt_b(cnt_b),
        .clip_r(clip_r), .clip_gr(clip_gr), .clip_gb(clip_gb), .clip_b(clip_b),
        .sog_sum_r(sog_sum_r), .sog_sum_gr(sog_sum_gr), .sog_sum_gb(sog_sum_gb), .sog_sum_b(sog_sum_b),
        .sog_cnt_r(sog_cnt_r), .sog_cnt_gr(sog_cnt_gr), .sog_cnt_gb(sog_cnt_gb), .sog_cnt_b(sog_cnt_b),
        .wp_r(wp_r), .wp_gr(wp_gr), .wp_gb(wp_gb), .wp_b(wp_b), .done(awb_done)
    );
    ae_hist u_ae_hist (
        .clk(clk), .rst_n(rst_n), .in_valid(fifo_rd), .in_data(fifo_data),
        .frame_end(fe), .in_ready(ae_ready), .busy(),
        .sum(ae_sum), .count(ae_count), .clip_cnt(ae_clip), .under_cnt(ae_under),
        .p50_q16(ae_p50), .p99_q16(ae_p99), .done(ae_done)
    );

    // 2x2 luma prefilter between the NUC tap and the FV core (S1-AF-02).
    // The tap is 511x255 (BPC drops one row/column), so the prefilter emits
    // 255x127 and af_fv's win3x3 254x126; ROI is the largest centred square.
    wire        af_pre_valid;
    wire [15:0] af_pre_data;
    wire        af_pre_sof, af_pre_eol;
    af_luma2x2 #(.W(W), .EOL_AT(W - 2)) u_af_pre (
        .clk(clk), .rst_n(rst_n),
        .in_valid(t0_nv), .in_data(t0_nd),
        .in_sof(t0_nv && (t0_nx == 0) && (t0_ny == 0)),
        .in_eol(t0_nv && (t0_nx >= W - 2)),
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

    wire [15:0] g_r_new, g_b_new, ae_gain_new;
    wire awb_ctrl_done, ae_ctrl_done;
    awb_ctrl #(.LOG_LUT(LOG_FILE), .EXP_LUT(EXP_FILE)) u_awb_ctrl (
        .clk(clk), .rst_n(rst_n), .start(awb_start), .method(2'd2), .enable(1'b1),
        .sum_r(sum_r), .sum_gr(sum_gr), .sum_gb(sum_gb), .sum_b(sum_b),
        .cnt_r(cnt_r), .cnt_gr(cnt_gr), .cnt_gb(cnt_gb), .cnt_b(cnt_b),
        .sog_sum_r(sog_sum_r), .sog_sum_gr(sog_sum_gr), .sog_sum_gb(sog_sum_gb), .sog_sum_b(sog_sum_b),
        .sog_cnt_r(sog_cnt_r), .sog_cnt_gr(sog_cnt_gr), .sog_cnt_gb(sog_cnt_gb), .sog_cnt_b(sog_cnt_b),
        .wp_r(wp_r), .wp_gr(wp_gr), .wp_gb(wp_gb), .wp_b(wp_b),
        .gain_r_q12(g_r_new), .gain_b_q12(g_b_new), .done(awb_ctrl_done)
    );
    ae_ctrl_m1 u_ae_ctrl (
        .clk(clk), .rst_n(rst_n), .start(ae_start), .enable(1'b1),
        .sum(ae_sum), .count(ae_count), .target(16'h7333),
        .gain_q12(ae_gain_new), .done(ae_ctrl_done)
    );

    assign g_r_mon = g_r;
    assign g_b_mon = g_b;
    assign ae_gain_mon = ae_gain;
    assign fv_mon = af_sum_fv[47:32];

    localparam TOP_START=3'd0, TOP_RUN=3'd1, TOP_FE=3'd2, TOP_STATS=3'd3, TOP_CTRL=3'd4, BOT_RUN=3'd5;
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state <= TOP_START; t_start <= 0; b_start <= 0; fe <= 0; gap <= 0;
            g_r <= 16'h1000; g_b <= 16'h1000; ae_gain <= 16'h1000;
            g_r_pend <= 16'h1000; g_b_pend <= 16'h1000; ae_pend <= 16'h1000;
            awb_start <= 0; ae_start <= 0; awb_seen <= 0; ae_seen <= 0;
        end else begin
            fe <= 0;
            case (state)
                TOP_START: begin
                    // One gain set per output frame: the bottom pair must not
                    // use gains that the top pair just computed, or the two
                    // halves would differ in brightness.
                    g_r <= g_r_pend; g_b <= g_b_pend; ae_gain <= ae_pend;
                    t_start <= 1; gap <= 0; awb_seen <= 0; ae_seen <= 0;
                    state <= TOP_RUN;
                end
                TOP_RUN: begin
                    t_start <= 0;
                    if (t0_done && t1_done) state <= TOP_FE;
                end
                TOP_FE: begin
                    gap <= gap + 1;
                    if ((gap > 32) && fifo_empty && awb_ready && ae_ready) begin
                        fe <= 1; state <= TOP_STATS;
                    end
                end
                TOP_STATS: begin
                    if (awb_done) awb_seen <= 1;
                    if (ae_done) ae_seen <= 1;
                    if ((awb_seen || awb_done) && (ae_seen || ae_done)) begin
                        awb_start <= 1; ae_start <= 1; state <= TOP_CTRL;
                    end
                end
                TOP_CTRL: begin
                    awb_start <= 0; ae_start <= 0;
                    if (awb_ctrl_done) begin g_r_pend <= g_r_new; g_b_pend <= g_b_new; awb_seen <= 0; end
                    if (ae_ctrl_done) begin ae_pend <= ae_gain_new; ae_seen <= 0; end
                    if ((awb_seen == 0) && (ae_seen == 0)) begin
                        b_start <= 1; state <= BOT_RUN;
                    end
                end
                BOT_RUN: begin
                    b_start <= 0;
                    if (vert_fe) state <= TOP_START;
                end
            endcase
        end
    end
endmodule
