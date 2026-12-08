`timescale 1ns/1ps
// Stage 3 front-end: 2x2 block average of the stitched frame.
// Keeps the background model at half resolution so it fits in BRAM on A7.
module ds_downsample2 #(
    parameter integer W = 960,
    parameter integer H = 448
)(
    input  wire        clk,
    input  wire        rst_n,
    input  wire        in_valid,
    input  wire [15:0] in_data,
    input  wire [9:0]  in_x,
    input  wire [8:0]  in_y,
    input  wire        frame_end,
    output reg         out_valid,
    output reg  [15:0] out_data,
    output reg  [8:0]  out_x,
    output reg  [7:0]  out_y,
    output reg         out_frame_end
);
    localparam integer DW = W / 2;
    localparam integer DH = H / 2;

    (* ram_style = "distributed" *) reg [15:0] row_sum [0:DW-1];
    reg [15:0] p_even, p_odd;

    wire [8:0] xh = in_x[9:1];
    wire [7:0] yh = in_y[8:1];
    wire [16:0] top_sum = {1'b0, p_even} + {1'b0, in_data};
    wire [15:0] top_avg = top_sum[16:1];
    wire [16:0] bot_sum = {1'b0, p_odd} + {1'b0, in_data};
    wire [15:0] bot_avg = bot_sum[16:1];
    wire [16:0] out_sum = {1'b0, row_sum[xh]} + {1'b0, bot_avg};

    // Reset-free write port so Vivado can infer distributed RAM.
    always @(posedge clk) begin
        if (in_valid && !in_y[0] && in_x[0])
            row_sum[xh] <= top_avg;
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            out_valid <= 1'b0;
            out_data  <= 16'd0;
            out_x     <= 9'd0;
            out_y     <= 8'd0;
            out_frame_end <= 1'b0;
            p_even    <= 16'd0;
            p_odd     <= 16'd0;
        end else begin
            out_valid <= 1'b0;
            out_frame_end <= 1'b0;
            if (in_valid) begin
                if (!in_y[0]) begin
                    if (!in_x[0]) begin
                        p_even <= in_data;
                    end
                end else begin
                    if (!in_x[0]) begin
                        p_odd <= in_data;
                    end else begin
                        out_data  <= out_sum[16:1];
                        out_valid <= 1'b1;
                        out_x     <= xh;
                        out_y     <= yh;
                        out_frame_end <= frame_end;
                    end
                end
            end
        end
    end
endmodule
