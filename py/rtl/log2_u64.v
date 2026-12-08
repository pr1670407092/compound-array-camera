`timescale 1ns/1ps
// log2(x) in Q8.8 (256 = one octave), combinational, 64-bit input.
module log2_u64 #(
    parameter LUT_FILE = "log2_lut.mem"
)(
    input  wire [63:0] x,
    output reg  signed [19:0] y
);
    (* rom_style = "distributed" *) reg [15:0] lut [0:256];
    initial $readmemh(LUT_FILE, lut);

    integer i;
    reg [5:0]  k;
    reg [63:0] norm;
    reg [7:0]  idx, frac;
    reg signed [16:0] d;
    reg signed [24:0] interp;

    always @* begin
        k = 0;
        for (i = 63; i >= 0; i = i - 1) begin
            if (x[i] && (k == 0)) k = i[5:0];
        end
        if (x == 64'd0) begin
            y = -20'sd32768;
        end else begin
            norm = x << (6'd63 - k);
            idx  = norm[62:55];
            frac = norm[54:47];
            d = $signed({1'b0, lut[idx + 1]}) - $signed({1'b0, lut[idx]});
            interp = d * $signed({1'b0, frac});
            y = $signed({1'b0, k}) * 256 + $signed({1'b0, lut[idx]}) + (interp >>> 8);
        end
    end
endmodule
