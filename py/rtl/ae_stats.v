`timescale 1ns/1ps
module ae_stats (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        in_valid,
    input  wire [15:0] in_data,
    input  wire        frame_end,
    output reg  [39:0] sum,
    output reg  [17:0] count,
    output reg  [17:0] clip_cnt,
    output reg         done
);
    reg [39:0] s;
    reg [17:0] c;
    reg [17:0] cl;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            s <= 0; c <= 0; cl <= 0;
            sum <= 0; count <= 0; clip_cnt <= 0; done <= 0;
        end else begin
            done <= 0;
            if (in_valid) begin
                s  <= s + in_data;
                c  <= c + 1;
                if (in_data >= 16'hF000) cl <= cl + 1;
            end
            if (frame_end) begin
                sum <= s;
                count <= c;
                clip_cnt <= cl;
                done <= 1;
                s <= 0; c <= 0; cl <= 0;
            end
        end
    end
endmodule
