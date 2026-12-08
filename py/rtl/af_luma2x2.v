`timescale 1ns/1ps
// 2x2 box / luma prefilter for the AF tap (S1-AF-02 remainder).
//
// The AF tap is the BPC/NUC output, 511x255 for a 512x256 source.  An RGGB
// 2x2 cell contains two G, one R and one B, so the integer average
//     q = (a + b + c + d + 2) >> 2
// is a luma-equivalent sample.  Pairing columns 0/1, 2/3, ... and rows 0/1,
// 2/3, ... discards the odd last column/row: 511x255 -> 255x127.
//
// Bubbles: quad_top/unified_top present roughly one pixel every three clocks,
// so the column counter, row parity and output row counter advance only on
// in_valid.  A completed pair is registered one cycle later.
//
// Row sync: in_sof (first tap pixel of the frame) resets the column counter,
// row parity and output row counter.  in_eol (the last tap column, 510 for a
// 512-wide source) closes the row.  out_sof is asserted with the first
// prefiltered pixel (output row 0, pair 0); out_eol with the last complete
// pair of the row (input column 509 for EOL_AT=510, 127 for EOL_AT=127).
module af_luma2x2 #(
    parameter integer W = 512,          // input row width (tap columns)
    parameter integer EOL_AT = W - 2,   // input column where in_eol is asserted
    parameter integer DEPTH = W / 2     // pair-sum row buffer depth
)(
    input  wire        clk,
    input  wire        rst_n,
    input  wire        in_valid,
    input  wire [15:0] in_data,
    input  wire        in_sof,
    input  wire        in_eol,
    output reg         out_valid,
    output reg  [15:0] out_data,
    output reg         out_sof,
    output reg         out_eol
);
    // Last input column that closes a complete pair.  EOL_AT is the discarded
    // tail column when it is even (510); for an even 128-wide frame the tail
    // itself is odd (127) and is the last complete pair.
    localparam integer LAST_PAIR_ODD = (EOL_AT % 2 == 0) ? (EOL_AT - 1) : EOL_AT;

    // Even-row column-pair sums (max 2*65535 = 131070, 17 bits).
    (* ram_style = "distributed" *) reg [16:0] rowbuf [0:DEPTH-1];

    reg [9:0]  col;       // input column within the row
    reg        parity;    // 0 = even input row (latch), 1 = odd (output)
    reg [6:0]  out_row;   // prefiltered output row 0..127
    reg [15:0] even_pix;  // first pixel of the current column pair

    wire [8:0]  pair_idx = col[9:1];
    wire [16:0] even_sum = {1'b0, even_pix} + {1'b0, in_data};
    wire [17:0] odd_sum  = {1'b0, rowbuf[pair_idx]} + {2'b0, even_pix}
                         + {2'b0, in_data} + 18'd2;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            col <= 0; parity <= 0; out_row <= 0; even_pix <= 0;
            out_valid <= 0; out_data <= 0; out_sof <= 0; out_eol <= 0;
        end else begin
            out_valid <= 0;
            out_sof <= 0;
            out_eol <= 0;

            if (in_valid) begin
                if (in_sof) begin
                    // First tap pixel: output row 0, pair 0 starts here.
                    col <= 10'd1;
                    parity <= 1'b0;
                    out_row <= 7'd0;
                    even_pix <= in_data;
                end else if (parity == 1'b0) begin
                    // Even input row: latch or write the pair sum.
                    if (col[0] == 1'b0) begin
                        even_pix <= in_data;
                    end else begin
                        rowbuf[pair_idx] <= even_sum;
                    end
                    if (in_eol) begin
                        parity <= 1'b1;
                        col <= 10'd0;
                    end else begin
                        col <= col + 10'd1;
                    end
                end else begin
                    // Odd input row: emit one prefiltered pixel per pair.
                    if (col[0] == 1'b1) begin
                        out_data <= odd_sum[17:2];
                        out_valid <= 1'b1;
                        out_sof <= (out_row == 7'd0) && (col == 10'd1);
                        out_eol <= (col == LAST_PAIR_ODD);
                    end else begin
                        even_pix <= in_data;
                    end
                    if (in_eol) begin
                        parity <= 1'b0;
                        col <= 10'd0;
                        out_row <= out_row + 7'd1;
                    end else begin
                        col <= col + 10'd1;
                    end
                end
            end
        end
    end
endmodule
