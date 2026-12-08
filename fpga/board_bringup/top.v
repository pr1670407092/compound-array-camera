module top (
    input  wire sys_clk,      // 50 MHz on-board oscillator
    input  wire sys_rst_n,    // low-active reset key
    output reg  [3:0] led
);
    reg [24:0] cnt;

    always @(posedge sys_clk or negedge sys_rst_n) begin
        if (!sys_rst_n) begin
            cnt <= 25'd0;
            led <= 4'b0001;
        end else if (cnt == 25'd24_999_999) begin
            cnt <= 25'd0;
            led <= {led[2:0], led[3]};
        end else begin
            cnt <= cnt + 1'b1;
        end
    end
endmodule
