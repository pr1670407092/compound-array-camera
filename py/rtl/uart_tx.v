`timescale 1ns/1ps
module uart_tx #(
    parameter integer CLK_HZ = 50_000_000,
    parameter integer BAUD   = 115200
)(
    input  wire       clk,
    input  wire       rst_n,
    input  wire       start,
    input  wire [7:0] data,
    output reg        tx,
    output reg        busy
);
    localparam integer DIV = CLK_HZ / BAUD;

    reg [9:0]  frame;
    reg [3:0]  nbits;
    reg [15:0] baud_cnt;
    reg        sending;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            tx <= 1'b1; busy <= 1'b0; sending <= 1'b0;
            frame <= 0; nbits <= 0; baud_cnt <= 0;
        end else if (!sending) begin
            tx <= 1'b1; busy <= 1'b0;
            if (start) begin
                frame <= {1'b1, data, 1'b0};
                sending <= 1'b1;
                busy <= 1'b1;
                baud_cnt <= 0;
                nbits <= 0;
                tx <= 1'b0;
            end
        end else begin
            if (baud_cnt == (DIV - 1)) begin
                baud_cnt <= 0;
                if (nbits == 9) begin
                    sending <= 1'b0;
                    busy <= 1'b0;
                    tx <= 1'b1;
                end else begin
                    nbits <= nbits + 1;
                    tx <= frame[nbits + 1];
                end
            end else begin
                baud_cnt <= baud_cnt + 1;
            end
        end
    end
endmodule
