`timescale 1ns/1ps
// One Bayer lane: source -> AE gain -> BPC -> NUC -> AWB gain -> vignette -> photo.
module quad_lane #(
    parameter integer W = 512,
    parameter integer H = 256,
    parameter SRC_FILE = "laneL.mem",
    parameter DEAD_FILE = "deadL.mem",
    parameter NB_FILE = "nucbL.mem",
    parameter NG_FILE = "nucgL.mem",
    parameter VMAP_FILE = "vmapL.mem"
)(
    input  wire        clk,
    input  wire        rst_n,
    input  wire        start,
    input  wire        ready,
    input  wire [15:0] ae_gain,
    input  wire [15:0] gain_r,
    input  wire [15:0] gain_b,
    output wire        done,
    output wire        nuc_valid,
    output wire [15:0] nuc_data,
    output wire [9:0]  nuc_x,
    output wire [8:0]  nuc_y,
    output wire        out_valid,
    output wire [15:0] out_data,
    output wire [9:0]  out_x,
    output wire [8:0]  out_y
);
    wire src_valid;
    wire [15:0] src_data;
    wire src_sof, src_eol;
    wire [9:0] src_x;
    wire [8:0] src_y;

    bayer_source #(.W(W), .H(H), .FILE(SRC_FILE)) u_src (
        .clk(clk), .rst_n(rst_n), .start(start), .ready(ready),
        .valid(src_valid), .data(src_data), .sof(src_sof), .eol(src_eol),
        .out_x(src_x), .out_y(src_y), .done(done)
    );

    // While the source is stalled it holds the same pixel; only advance the
    // pipeline when ready was high, otherwise pixels repeat downstream.
    wire src_fire = src_valid && ready;

    wire exp_valid;
    wire [15:0] exp_data;
    wire exp_sof, exp_eol;
    sim_exposure u_exp (
        .clk(clk), .rst_n(rst_n), .in_valid(src_fire), .in_data(src_data),
        .in_sof(src_sof && src_fire), .in_eol(src_eol && src_fire), .gain_q12(ae_gain),
        .out_valid(exp_valid), .out_data(exp_data), .out_sof(exp_sof), .out_eol(exp_eol)
    );

    wire bpc_valid;
    wire [15:0] bpc_data;
    wire [9:0] bpc_x;
    wire [8:0] bpc_y;
    bad_pixel_correct #(.W(W), .H(H), .DEAD_FILE(DEAD_FILE)) u_bpc (
        .clk(clk), .rst_n(rst_n), .in_valid(exp_valid), .in_data(exp_data),
        .in_sof(exp_sof), .in_eol(exp_eol),
        .out_valid(bpc_valid), .out_data(bpc_data), .out_x(bpc_x), .out_y(bpc_y)
    );

    wire nuc_v;
    wire [15:0] nuc_d;
    wire [9:0] nuc_xx;
    wire [8:0] nuc_yy;
    column_nuc #(.W(W), .B_FILE(NB_FILE), .G_FILE(NG_FILE)) u_nuc (
        .clk(clk), .rst_n(rst_n), .in_valid(bpc_valid), .in_data(bpc_data),
        .in_x(bpc_x), .in_y(bpc_y),
        .out_valid(nuc_v), .out_data(nuc_d), .out_x(nuc_xx), .out_y(nuc_yy)
    );
    assign nuc_valid = nuc_v;
    assign nuc_data = nuc_d;
    assign nuc_x = nuc_xx;
    assign nuc_y = nuc_yy;

    wire awb_valid;
    wire [15:0] awb_data;
    wire [9:0] awb_x;
    wire [8:0] awb_y;
    awb_gain u_awb (
        .clk(clk), .rst_n(rst_n), .enable(1'b1),
        .in_valid(nuc_v), .in_data(nuc_d), .in_x(nuc_xx), .in_y(nuc_yy),
        .gain_r_q12(gain_r), .gain_b_q12(gain_b),
        .out_valid(awb_valid), .out_data(awb_data), .out_x(awb_x), .out_y(awb_y)
    );

    wire vig_valid;
    wire [15:0] vig_data;
    wire [9:0] vig_x;
    wire [8:0] vig_y;
    vignette_correct #(.W(W), .H(H), .V_FILE(VMAP_FILE)) u_vig (
        .clk(clk), .rst_n(rst_n), .in_valid(awb_valid), .in_data(awb_data),
        .in_x(awb_x), .in_y(awb_y),
        .out_valid(vig_valid), .out_data(vig_data), .out_x(vig_x), .out_y(vig_y)
    );

    photometric_correct #(.W(W)) u_ph (
        .clk(clk), .rst_n(rst_n), .in_valid(vig_valid), .in_data(vig_data),
        .in_x(vig_x), .in_y(vig_y),
        .out_valid(out_valid), .out_data(out_data), .out_x(out_x), .out_y(out_y)
    );
endmodule
