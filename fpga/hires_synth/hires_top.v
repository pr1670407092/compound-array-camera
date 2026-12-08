`timescale 1ns/1ps
// 2-lane bicubic + hard/feather stitch demo (512x256 -> 960x256).
// This frame-replay path is demo-only: bicubic_shift.v keeps fixed 512x256
// ranges and an unsigned Q16 FX/FY phase.  The mesh/total-map path is the
// resolution-parameterized one (see hires_totalmap_top.v).
module hires_top #(
    parameter L_FILE = "G:/python-G/phd/photo/py/data/board/C05/laneL.mem",
    parameter R_FILE = "G:/python-G/phd/photo/py/data/board/C05/laneR.mem",
    parameter WGT_FILE = "G:/python-G/phd/photo/py/data/board/C05/feather_w.mem",
    parameter integer IX_L = 0,
    parameter integer IY_L = 0,
    parameter integer FX_L = 0,
    parameter integer FY_L = 0,
    parameter integer IX_R = 3,
    parameter integer IY_R = 2,
    parameter integer FX_R = 0,
    parameter integer FY_R = 0
)(
    input  wire        clk,
    input  wire        rst_n,
    input  wire        start,
    output wire        out_valid,
    output wire [15:0] out_data,
    output wire [9:0]  out_x,
    output wire [8:0]  out_y,
    output reg         frame_end
);
    wire l_valid, r_valid;
    wire [15:0] l_data, r_data;
    wire [9:0] l_x, r_x;
    wire [8:0] l_y, r_y;
    wire l_done, r_done;
    wire row_done;
    reg  frame_run;

    bicubic_shift #(
        .W(512), .H(256), .IX(IX_L), .IY(IY_L), .FX(FX_L), .FY(FY_L),
        .SRC_FILE(L_FILE)
    ) u_l (
        .clk(clk), .rst_n(rst_n), .start(start), .pause(1'b0),
        .out_valid(l_valid), .out_data(l_data), .out_x(l_x), .out_y(l_y), .done(l_done)
    );
    bicubic_shift #(
        .W(512), .H(256), .IX(IX_R), .IY(IY_R), .FX(FX_R), .FY(FY_R),
        .SRC_FILE(R_FILE)
    ) u_r (
        .clk(clk), .rst_n(rst_n), .start(start), .pause(1'b0),
        .out_valid(r_valid), .out_data(r_data), .out_x(r_x), .out_y(r_y), .done(r_done)
    );

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) frame_end <= 0;
        else begin
            frame_end <= 0;
            if (row_done && (out_y == 9'd255)) frame_end <= 1;
        end
    end

    // A one-cycle start pulse must keep the stitch enabled for the frame;
    // start held high keeps it running continuously.
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) frame_run <= 0;
        else if (start) frame_run <= 1;
        else if (row_done && (out_y == 9'd255)) frame_run <= 0;
    end

    stitch_rowbuf_pp #(
        .W(512), .H(256), .OVERLAP(64),
        .WGT_FILE(WGT_FILE)
    ) u_stitch (
        .clk(clk), .rst_n(rst_n), .run(frame_run), .y(l_y),
        .l_valid(l_valid), .l_data(l_data), .l_x(l_x),
        .r_valid(r_valid), .r_data(r_data), .r_x(r_x),
        .out_valid(out_valid), .out_data(out_data), .out_x(out_x), .out_y(out_y),
        .row_done(row_done)
    );
endmodule
