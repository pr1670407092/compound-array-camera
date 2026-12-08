`timescale 1ns/1ps
module ae_ctrl (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        done,
    input  wire [39:0] sum,
    input  wire [17:0] count,
    input  wire [15:0] target,
    output reg  [15:0] gain_q12
);
    reg [1:0]  state;
    reg [39:0] s_reg;
    reg [17:0] c_reg;
    reg [55:0] total;
    reg [55:0] band;
    reg [15:0] gnext;

    initial gain_q12 = 16'h1000;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state <= 0;
            gain_q12 <= 16'h1000;
        end else begin
            case (state)
                2'd0: begin
                    if (done) begin
                        s_reg <= sum;
                        c_reg <= count;
                        state <= 2'd1;
                    end
                end
                2'd1: begin
                    total <= target * c_reg;
                    state <= 2'd2;
                end
                2'd2: begin
                    band <= total >> 6;
                    state <= 2'd3;
                end
                2'd3: begin
                    if (s_reg > (total + band)) begin
                        if (s_reg > (total + (total >> 2)))
                            gnext = gain_q12 - (gain_q12 >> 2);
                        else
                            gnext = gain_q12 - (gain_q12 >> 4);
                    end else if ((s_reg + band) < total) begin
                        if ((s_reg + (total >> 2)) < total)
                            gnext = gain_q12 + (gain_q12 >> 2);
                        else
                            gnext = gain_q12 + (gain_q12 >> 4);
                    end else begin
                        gnext = gain_q12;
                    end
                    if (gnext < 16'h0400) gnext = 16'h0400;
                    if (gnext > 16'h8000) gnext = 16'h8000;
                    gain_q12 <= gnext;
                    state <= 2'd0;
                end
            endcase
        end
    end
endmodule
