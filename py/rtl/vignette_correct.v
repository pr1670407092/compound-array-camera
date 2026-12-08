`timescale 1ns/1ps
// 64x64 inverse-vignetting grid, bilinear interpolation, Q1.16 gain.
module vignette_correct #(
    parameter integer W = 512,
    parameter integer H = 256,
    parameter integer N = 64,
    parameter         V_FILE = "vmap.mem"
)(
    input  wire        clk,
    input  wire        rst_n,
    input  wire        in_valid,
    input  wire [15:0] in_data,
    input  wire [9:0]  in_x,
    input  wire [8:0]  in_y,
    output reg         out_valid,
    output reg  [15:0] out_data,
    output reg  [9:0]  out_x,
    output reg  [8:0]  out_y
);
    (* rom_style = "block" *) reg [17:0] grid [0:N*N-1];
    initial $readmemh(V_FILE, grid);

    // Clamp the last partial cell to the final grid node, matching the
    // floating-point reference (the previous N-2 mapping made x=504 jump
    // back to cell 62).
    wire [5:0] gx = (in_x >= (W - (W / N))) ? (N - 1) : (in_x / (W / N));
    wire [5:0] gy = (in_y >= (H - (H / N))) ? (N - 1) : (in_y / (H / N));
    wire [5:0] gx1 = (gx == (N - 1)) ? (N - 1) : (gx + 1);
    wire [5:0] gy1 = (gy == (N - 1)) ? (N - 1) : (gy + 1);
    wire [2:0] fx = (gx == (N - 1)) ? 3'd0 : in_x[2:0];
    wire [1:0] fy = (gy == (N - 1)) ? 2'd0 : in_y[1:0];

    wire [17:0] g00 = grid[gy * N + gx];
    wire [17:0] g01 = grid[gy * N + gx1];
    wire [17:0] g10 = grid[gy1 * N + gx];
    wire [17:0] g11 = grid[gy1 * N + gx1];

    reg [21:0] top, bot;
    reg [23:0] gq_comb;
    always @* begin
        top = g00 * (8 - fx) + g01 * fx;
        bot = g10 * (8 - fx) + g11 * fx;
        gq_comb = (top * (4 - fy) + bot * fy) >> 5;
    end

    reg        v1;
    reg [15:0] d1;
    reg [9:0]  x1;
    reg [8:0]  y1;
    reg [23:0] g1;
    reg [39:0] prod;
    reg [39:0] rnd;
    reg [39:0] shifted;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            v1 <= 0; d1 <= 0; x1 <= 0; y1 <= 0; g1 <= 0;
            out_valid <= 0; out_data <= 0; out_x <= 0; out_y <= 0;
            prod <= 0; rnd <= 0; shifted <= 0;
        end else begin
            // Stage 1: grid interpolation.
            v1 <= in_valid;
            d1 <= in_data;
            x1 <= in_x;
            y1 <= in_y;
            g1 <= gq_comb;

            // Stage 2: multiply and saturate.
            out_valid <= v1;
            out_x <= x1;
            out_y <= y1;
            prod = d1 * g1;
            rnd  = prod + 40'sd32768;
            shifted = rnd >>> 16;
            if (shifted > 40'sd65535)
                out_data <= 16'hFFFF;
            else
                out_data <= shifted[15:0];
        end
    end
endmodule
