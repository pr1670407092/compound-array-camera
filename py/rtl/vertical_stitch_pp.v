`timescale 1ns/1ps
// Vertical stitch for the 2x2 demo: top rows stream out; top overlap is
// buffered, then blended when the delayed bottom pair runs.
// Widths derive from W/HTOP/VOVER; the demo defaults are bit-identical.
module vertical_stitch_pp #(
    parameter integer W = 960,
    parameter integer HTOP = 255,
    parameter integer VOVER = 62,
    parameter integer XW = $clog2(W),
    parameter integer YW = $clog2(HTOP) + 1,
    parameter integer OYW = $clog2(2 * HTOP - VOVER),
    parameter integer AW = $clog2(VOVER * W) + 1
)(
    input  wire        clk,
    input  wire        rst_n,
    input  wire        top_valid,
    input  wire [15:0] top_data,
    input  wire [XW-1:0] top_x,
    input  wire [YW-1:0] top_y,
    input  wire        bot_valid,
    input  wire [15:0] bot_data,
    input  wire [XW-1:0] bot_x,
    input  wire [YW-1:0] bot_y,
    output reg         out_valid,
    output reg  [15:0] out_data,
    output reg  [XW-1:0] out_x,
    output reg  [OYW-1:0] out_y,
    output reg         frame_end
);
    localparam integer VSTART = HTOP - VOVER;

    (* ram_style = "block" *) reg [15:0] topbuf [0:VOVER*W-1];
    reg [15:0] top_q, bot_q;
    reg [XW-1:0] xq;
    reg [YW-1:0] yq;
    reg [16:0] wq;
    reg        bq_valid;
    reg [31:0] blend;

    wire [AW-1:0] wr_addr = (top_y - VSTART) * W + top_x;
    // Reads past the overlap are unused; bound the address to 0 so it never
    // exceeds the VOVER*W top buffer.
    wire [AW-1:0] rd_addr = (bot_y < VOVER) ? (bot_y * W + bot_x) : {AW{1'b0}};
    // Hard seam at the middle of the vertical overlap (research stitch_hard).
    // 65536 selects the top word, 0 selects the bottom word; the mixer then
    // returns that word exactly (no blending).
    wire [16:0] wq_now = (bot_y < (VOVER / 2)) ? 17'd65536 : 17'd0;

    always @(posedge clk) begin
        if (top_valid && (top_y >= VSTART))
            topbuf[wr_addr] <= top_data;
        // Prefetch one cycle ahead so the top-buffer word aligns with the
        // bottom pixel registered on the same edge.
        top_q <= topbuf[rd_addr];
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            out_valid <= 0; out_data <= 0; out_x <= 0; out_y <= 0; frame_end <= 0;
            bot_q <= 0; xq <= 0; yq <= 0; wq <= 0;
            bq_valid <= 0;
        end else begin
            out_valid <= 0;
            frame_end <= 0;
            bq_valid <= bot_valid;

            // Top non-overlap streams directly.
            if (top_valid && (top_y < VSTART)) begin
                out_valid <= 1;
                out_data <= top_data;
                out_x <= top_x;
                out_y <= top_y;
            end

            // All bottom pixels are delayed one cycle; the overlap uses the
            // prefetched top word. No extra flush stage, so the last overlap
            // pixel and the first direct pixel cannot collide.
            if (bot_valid) begin
                bot_q <= bot_data;
                xq <= bot_x;
                yq <= bot_y;
                wq <= wq_now;
            end
            if (bq_valid) begin
                out_valid <= 1;
                out_x <= xq;
                out_y <= VSTART + yq;
                if (yq < VOVER) begin
                    blend = (top_q * wq) + (bot_q * (65536 - wq)) + 32768;
                    out_data <= blend[31:16];
                end else begin
                    out_data <= bot_q;
                end
                if ((yq == HTOP - 1) && (xq == W - 1))
                    frame_end <= 1;
            end
        end
    end
endmodule
