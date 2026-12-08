`timescale 1ns/1ps
// 2^x for x in Q8.8, output Q16.16.
module exp2_q16 #(
    parameter LUT_FILE = "exp2_lut.mem"
)(
    input  wire signed [19:0] x,
    output reg  [31:0] y
);
    (* rom_style = "distributed" *) reg [16:0] lut [0:255];
    initial $readmemh(LUT_FILE, lut);

    integer sh;
    reg [7:0] frac;
    reg [16:0] base;

    always @* begin
        frac = x[7:0];
        base = lut[frac];
        sh = x >>> 8;
        if (sh >= 16)
            y = 32'hFFFF_FFFF;
        else if (sh >= 0)
            y = base << sh;
        else if (sh > -24)
            y = base >> (-sh);
        else
            y = 32'd0;
    end
endmodule
