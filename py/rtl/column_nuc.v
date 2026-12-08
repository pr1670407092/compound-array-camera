`timescale 1ns/1ps
module column_nuc #(
    parameter integer W = 512,
    parameter         B_FILE = "nuc_b.mem",
    parameter         G_FILE = "nuc_g.mem"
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
    (* rom_style = "distributed" *) reg signed [15:0] nb [0:W-1];
    (* rom_style = "distributed" *) reg        [16:0] ng [0:W-1];

    initial begin
        $readmemh(B_FILE, nb);
        $readmemh(G_FILE, ng);
    end

    wire signed [15:0] nb_r = nb[in_x];
    wire        [16:0] ng_r = ng[in_x];

    reg signed [17:0] diff;
    reg signed [39:0] prod;
    reg signed [39:0] rnd;
    reg signed [39:0] shifted;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            out_valid <= 0; out_data <= 0; out_x <= 0; out_y <= 0;
        end else begin
            out_valid <= in_valid;
            out_x <= in_x;
            out_y <= in_y;
            diff = $signed({1'b0, in_data}) - $signed(nb_r);
            prod = diff * $signed({1'b0, ng_r});
            rnd  = prod + 40'sd32768;
            shifted = rnd >>> 16;
            if (shifted < 0)
                out_data <= 16'd0;
            else if (shifted > 40'sd65535)
                out_data <= 16'hFFFF;
            else
                out_data <= shifted[15:0];
        end
    end
endmodule
