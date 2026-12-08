`timescale 1ns/1ps
module chain_top #(
    parameter integer W = 512,
    parameter integer H = 256,
    parameter integer OVERLAP = 64,
    parameter integer OFF_LX = 0,
    parameter integer OFF_LY = 0,
    parameter integer OFF_RX = 0,
    parameter integer OFF_RY = 0,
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
    parameter PG_L = 4096,
    parameter PO_L = 0,
    parameter PG_R = 4096,
    parameter PO_R = 0,
    parameter WGT_FILE = "feather_w.mem"
)(
    input  wire        clk,
    input  wire        rst_n,
    input  wire        run,
    input  wire        ae_en,
    input  wire [15:0] gain_q12,
    output wire        out_valid,
    output wire [15:0] out_data,
    output wire [9:0]  out_x,
    output wire [8:0]  out_y,
    output reg         frame_end,
    output wire [39:0] ae_sum,
    output wire [17:0] ae_count,
    output wire        ae_done,
    output wire [15:0] ae_gain
);
    reg [1:0] fsm;
    reg       preload;
    reg       run_s;
    reg [8:0] src_y;
    reg [8:0] row_y;
    wire      preload_done;
    wire      row_done;
    wire      src_start;

    wire        l_src_valid;
    wire [15:0] l_src_data;
    wire        l_sof, l_eol, l_done;
    wire        r_src_valid;
    wire [15:0] r_src_data;
    wire        r_sof, r_eol, r_done;

    bram_source #(.W(W), .H(H), .OFF_X(OFF_LX), .OFF_Y(OFF_LY), .FILE(L_FILE)) u_lsrc (
        .clk(clk), .rst_n(rst_n), .start(src_start), .y(src_y),
        .valid(l_src_valid), .data(l_src_data), .sof(l_sof), .eol(l_eol), .done(l_done)
    );
    bram_source #(.W(W), .H(H), .OFF_X(OFF_RX), .OFF_Y(OFF_RY), .FILE(R_FILE)) u_rsrc (
        .clk(clk), .rst_n(rst_n), .start(src_start), .y(src_y),
        .valid(r_src_valid), .data(r_src_data), .sof(r_sof), .eol(r_eol), .done(r_done)
    );

    wire        l_exp_valid;
    wire [15:0] l_exp_data;
    wire        l_exp_sof, l_exp_eol;
    wire        r_exp_valid;
    wire [15:0] r_exp_data;
    wire        r_exp_sof, r_exp_eol;

    wire [15:0] gain_ctrl;
    wire [15:0] gain_used = ae_en ? gain_ctrl : gain_q12;

    sim_exposure u_lexp (
        .clk(clk), .rst_n(rst_n), .in_valid(l_src_valid), .in_data(l_src_data),
        .in_sof(l_sof), .in_eol(l_eol), .gain_q12(gain_used),
        .out_valid(l_exp_valid), .out_data(l_exp_data), .out_sof(l_exp_sof), .out_eol(l_exp_eol)
    );
    sim_exposure u_rexp (
        .clk(clk), .rst_n(rst_n), .in_valid(r_src_valid), .in_data(r_src_data),
        .in_sof(r_sof), .in_eol(r_eol), .gain_q12(gain_used),
        .out_valid(r_exp_valid), .out_data(r_exp_data), .out_sof(r_exp_sof), .out_eol(r_exp_eol)
    );

    wire        l_bpc_valid, r_bpc_valid;
    wire [15:0] l_bpc_data, r_bpc_data;
    wire [9:0]  l_bpc_x, r_bpc_x;
    wire [8:0]  l_bpc_y, r_bpc_y;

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

    wire        l_nuc_valid, r_nuc_valid;
    wire [15:0] l_nuc_data, r_nuc_data;
    wire [9:0]  l_nuc_x, r_nuc_x;
    wire [8:0]  l_nuc_y, r_nuc_y;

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

    wire        l_vig_valid, r_vig_valid;
    wire [15:0] l_vig_data, r_vig_data;
    wire [9:0]  l_vig_x, r_vig_x;
    wire [8:0]  l_vig_y, r_vig_y;

    vignette_correct #(.W(W), .H(H), .V_FILE(VL_FILE)) u_lvig (
        .clk(clk), .rst_n(rst_n), .in_valid(l_nuc_valid), .in_data(l_nuc_data),
        .in_x(l_nuc_x), .in_y(l_nuc_y),
        .out_valid(l_vig_valid), .out_data(l_vig_data), .out_x(l_vig_x), .out_y(l_vig_y)
    );
    vignette_correct #(.W(W), .H(H), .V_FILE(VR_FILE)) u_rvig (
        .clk(clk), .rst_n(rst_n), .in_valid(r_nuc_valid), .in_data(r_nuc_data),
        .in_x(r_nuc_x), .in_y(r_nuc_y),
        .out_valid(r_vig_valid), .out_data(r_vig_data), .out_x(r_vig_x), .out_y(r_vig_y)
    );

    wire        l_ph_valid, r_ph_valid;
    wire [15:0] l_ph_data, r_ph_data;
    wire [9:0]  l_ph_x, r_ph_x;
    wire [8:0]  l_ph_y, r_ph_y;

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

    stitch_rowbuf #(.W(W), .OVERLAP(OVERLAP), .WGT_FILE(WGT_FILE)) u_stitch (
        .clk(clk), .rst_n(rst_n), .run(run_s), .preload(preload), .y(row_y),
        .l_valid(l_ph_valid), .l_data(l_ph_data), .l_x(l_ph_x),
        .r_valid(r_ph_valid), .r_data(r_ph_data), .r_x(r_ph_x),
        .src_start(src_start), .preload_done(preload_done),
        .out_valid(out_valid), .out_data(out_data), .out_x(out_x), .out_y(out_y),
        .row_done(row_done), .pause()
    );

    ae_stats u_ae_stats (
        .clk(clk), .rst_n(rst_n),
        .in_valid(l_nuc_valid), .in_data(l_nuc_data),
        .frame_end(frame_end),
        .sum(ae_sum), .count(ae_count), .clip_cnt(), .done(ae_done)
    );

    ae_ctrl u_ae_ctrl (
        .clk(clk), .rst_n(rst_n), .done(ae_done),
        .sum(ae_sum), .count(ae_count), .target(16'h7333),
        .gain_q12(gain_ctrl)
    );

    assign ae_gain = gain_ctrl;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            fsm <= 0; preload <= 0; run_s <= 0; src_y <= 0; row_y <= 0; frame_end <= 0;
        end else begin
            preload <= 0;
            frame_end <= 0;
            case (fsm)
                2'd0: begin
                    if (run) begin
                        preload <= 1;
                        src_y <= 0;
                        row_y <= 0;
                        run_s <= 0;
                        fsm <= 1;
                    end
                end
                2'd1: begin
                    if (preload_done) begin
                        src_y <= 1;
                        row_y <= 0;
                        run_s <= 1;
                        fsm <= 2;
                    end
                end
                2'd2: begin
                    if (row_done) begin
                        if (row_y == (H - 2)) begin
                            frame_end <= 1;
                            run_s <= 0;
                            fsm <= 0;
                        end else begin
                            row_y <= row_y + 1;
                            src_y <= src_y + 1;
                        end
                    end
                end
            endcase
        end
    end
endmodule
