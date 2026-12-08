`timescale 1ns/1ps
module debounce_toggle #(
    parameter integer N = 20
)(
    input  wire clk,
    input  wire rst_n,
    input  wire key_in,
    output reg  out
);
    reg [1:0]        sync;
    reg [N-1:0]      cnt;
    reg              key_d;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            sync <= 2'b11;
            cnt <= 0;
            key_d <= 1'b1;
            out <= 1'b0;
        end else begin
            sync <= {sync[0], key_in};
            if (sync[1] == key_d) begin
                cnt <= 0;
            end else if (cnt == ((1 << N) - 1)) begin
                key_d <= sync[1];
                out <= ~out;
                cnt <= 0;
            end else begin
                cnt <= cnt + 1;
            end
        end
    end
endmodule
