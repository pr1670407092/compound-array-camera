`timescale 1ns/1ps
module bram_source #(
    parameter integer W = 512,
    parameter integer H = 256,
    parameter integer OFF_X = 0,
    parameter integer OFF_Y = 0,
    parameter         FILE = "lane.mem"
)(
    input  wire        clk,
    input  wire        rst_n,
    input  wire        start,
    input  wire [8:0]  y,
    output reg         valid,
    output reg  [15:0] data,
    output reg         sof,
    output reg         eol,
    output reg         done
);
    reg [15:0] img [0:W*H-1];
    integer i;
    initial $readmemh(FILE, img);

    reg        running;
    reg [9:0]  x;
    integer    sx, sy, addr;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            running <= 0; valid <= 0; sof <= 0; eol <= 0; done <= 0; x <= 0;
            data <= 0;
        end else if (start && !running) begin
            running <= 1;
            x <= 0;
            done <= 0;
        end else if (running) begin
            valid <= 1;
            sof <= (x == 0) && (y == 0);
            eol <= (x == W);
            sx = x + OFF_X;
            if (sx < 0) sx = 0;
            if (sx > (W - 1)) sx = (W - 1);
            sy = y + OFF_Y;
            if (sy < 0) sy = 0;
            if (sy > (H - 1)) sy = (H - 1);
            addr = sy * W + sx;
            data <= img[addr];
            if (x == W) begin
                running <= 0;
                done <= 1;
            end else begin
                x <= x + 1;
            end
        end else begin
            valid <= 0; sof <= 0; eol <= 0; done <= 0;
        end
    end
endmodule
