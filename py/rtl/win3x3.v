`timescale 1ns/1ps
module win3x3 #(
    parameter integer W = 512,
    parameter integer H = 256
)(
    input  wire        clk,
    input  wire        rst_n,
    input  wire        in_valid,
    input  wire [15:0] in_data,
    input  wire        in_sof,
    input  wire        in_eol,
    output reg         out_valid,
    output reg  [15:0] w00, w01, w02,
    output reg  [15:0] w10, w11, w12,
    output reg  [15:0] w20, w21, w22,
    output reg  [9:0]  out_x,
    output reg  [8:0]  out_y
);
    (* ram_style = "distributed" *) reg [15:0] lb0 [0:W-1];
    (* ram_style = "distributed" *) reg [15:0] lb1 [0:W-1];
    (* ram_style = "distributed" *) reg [15:0] lb2 [0:W-1];

    reg [1:0]  wr;
    integer    x, y, c;
    reg [1:0]  p1, p2;
    wire [8:0] raddr = (x < W) ? x[8:0] : (W - 1);
    wire [15:0] r0 = lb0[raddr];
    wire [15:0] r1 = lb1[raddr];
    wire [15:0] r2 = lb2[raddr];
    wire [15:0] prev_w = (p1 == 0) ? r0 : ((p1 == 1) ? r1 : r2);
    wire [15:0] top_w  = (p2 == 0) ? r0 : ((p2 == 1) ? r1 : r2);
    // A frame can be shorter than H (BPC/NUC emit H-1 rows); in_sof restarts
    // the row counter and bank rotation so the window phase cannot drift.
    wire [1:0] wbank = in_sof ? 2'd0 : wr;

    reg [15:0] prev_d1, prev_d2;
    reg [15:0] top_d1,  top_d2;
    reg [15:0] cur_d1,  cur_d2;

    always @* begin
        p1 = (wr == 0) ? 2 : wr - 1;
        p2 = (wr == 2) ? 0 : wr + 1;
        c  = (x >= 1) ? (x - 1) : 0;
    end

    always @(posedge clk) begin
        if (in_valid && (x < W)) begin
            if (wbank == 0) lb0[x] <= in_data;
            else if (wbank == 1) lb1[x] <= in_data;
            else lb2[x] <= in_data;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            wr <= 0; x <= 0; y <= 0; out_valid <= 0; out_x <= 0; out_y <= 0;
            prev_d1 <= 0; prev_d2 <= 0; top_d1 <= 0; top_d2 <= 0; cur_d1 <= 0; cur_d2 <= 0;
            w00 <= 0; w01 <= 0; w02 <= 0; w10 <= 0; w11 <= 0; w12 <= 0; w20 <= 0; w21 <= 0; w22 <= 0;
        end else if (in_valid) begin
            if (in_sof) begin
                x <= 1; y <= 0; wr <= 0;
                cur_d1 <= in_data;  cur_d2 <= in_data;
                prev_d1 <= 0; prev_d2 <= 0;
                top_d1 <= 0;  top_d2 <= 0;
                w00 <= in_data; w01 <= in_data; w02 <= in_data;
                w10 <= in_data; w11 <= in_data; w12 <= in_data;
                w20 <= in_data; w21 <= in_data; w22 <= in_data;
                out_valid <= 0; out_x <= 0; out_y <= 0;
            end else begin
            if (y == 0) begin
                w00 <= cur_d2; w01 <= cur_d1; w02 <= in_data;
                w10 <= cur_d2; w11 <= cur_d1; w12 <= in_data;
            end else if (y == 1) begin
                w00 <= prev_d2; w01 <= prev_d1; w02 <= prev_w;
                w10 <= prev_d2; w11 <= prev_d1; w12 <= prev_w;
            end else begin
                w00 <= top_d2; w01 <= top_d1; w02 <= top_w;
                w10 <= prev_d2; w11 <= prev_d1; w12 <= prev_w;
            end
            w20 <= cur_d2; w21 <= cur_d1; w22 <= in_data;

            out_valid <= (x >= 1) && (y >= 1);
            out_x <= c;
            out_y <= (y >= 1) ? (y - 1) : 9'd0;

            if (x == 0) begin
                cur_d1 <= in_data;  cur_d2 <= in_data;
                prev_d1 <= prev_w;  prev_d2 <= prev_w;
                top_d1 <= top_w;    top_d2 <= top_w;
            end else begin
                cur_d1 <= in_data;  cur_d2 <= cur_d1;
                prev_d1 <= prev_w;  prev_d2 <= prev_d1;
                top_d1 <= top_w;    top_d2 <= top_d1;
            end

            if (in_eol) begin
                wr <= (wr == 2) ? 0 : wr + 1;
                x  <= 0;
                y  <= (y == (H - 1)) ? 0 : y + 1;
            end else begin
                x <= x + 1;
            end
            end
        end else begin
            out_valid <= 0;
        end
    end
endmodule
