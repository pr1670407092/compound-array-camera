module top (
    input  wire clk,
    input  wire rst_n,
    output wire [3:0] led
);
    reg [23:0] cnt;
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            cnt <= 24'd0;
        else
            cnt <= cnt + 1'b1;
    end
    assign led = cnt[23:20];
endmodule
