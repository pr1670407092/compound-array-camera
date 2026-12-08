`timescale 1ns/1ps
// M1 step-controller wrapper: adapts ae_ctrl (done-in, 4-cycle FSM) to the
// start/done frame handshake used by the unified/quad tops.  count is
// truncated to the core's 18 bits; a 512x256 lane has 130,305 pixels.
module ae_ctrl_m1 (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        start,
    input  wire        enable,
    input  wire [39:0] sum,
    input  wire [23:0] count,
    input  wire [15:0] target,
    output wire [15:0] gain_q12,
    output reg         done
);
    wire [15:0] core_gain;
    reg [2:0] cnt;

    ae_ctrl u_core (
        .clk(clk), .rst_n(rst_n), .done(start && enable),
        .sum(sum), .count(count[17:0]), .target(target), .gain_q12(core_gain)
    );

    assign gain_q12 = enable ? core_gain : 16'h1000;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            cnt <= 0;
            done <= 0;
        end else begin
            done <= 0;
            if (start && enable && (cnt == 0)) cnt <= 3'd1;
            else if (cnt != 0) begin
                if (cnt == 3'd4) begin
                    cnt <= 0;
                    done <= 1;
                end else begin
                    cnt <= cnt + 1;
                end
            end
        end
    end
endmodule
