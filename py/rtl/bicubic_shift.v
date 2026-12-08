`timescale 1ns/1ps
// Frame-replay bicubic resampler with a synchronous source ROM.
// One output pixel per 16 source reads (~2 cycles per tap).
module bicubic_shift #(
    parameter integer W = 512,
    parameter integer H = 256,
    parameter integer IX = 0,
    parameter integer IY = 0,
    parameter integer FX = 32768,
    parameter integer FY = 32768,
    parameter         SRC_FILE = "lane.mem"
)(
    input  wire        clk,
    input  wire        rst_n,
    input  wire        start,
    input  wire        pause,
    output reg         out_valid,
    output reg  [15:0] out_data,
    output reg  [9:0]  out_x,
    output reg  [8:0]  out_y,
    output reg         done
);
    (* rom_style = "block" *) reg [15:0] img [0:W*H-1];
    initial $readmemh(SRC_FILE, img);

    // Keys cubic with a=-0.75 (OpenCV INTER_CUBIC), evaluated in Q16 with
    // 64-bit exact polynomial numerators and round-to-nearest.
    function signed [31:0] cub_w;
        input [15:0] f;
        input integer k;
        reg signed [63:0] F, F2, F3, num;
        begin
            F  = $signed({16'b0, f});
            F2 = F * F;
            F3 = F2 * F;
            case (k)
                // w0 = -3F(F-2^16)^2 / (4*2^32)
                0: num = -3*F3 + 6*F2*64'sd65536 - 3*F*64'sd4294967296;
                // w1 = (5F^3 - 9F^2*2^16 + 4*2^48) / (4*2^32)
                1: num =  5*F3 - 9*F2*64'sd65536 + 64'sd1125899906842624;
                // w2 = (-5F^3 + 6F^2*2^16 + 3F*2^32) / (4*2^32)
                2: num = -5*F3 + 6*F2*64'sd65536 + 3*F*64'sd4294967296;
                // w3 = (3F^3 - 3F^2*2^16) / (4*2^32)
                default: num = 3*F3 - 3*F2*64'sd65536;
            endcase
            cub_w = (num + 64'sd8589934592) >>> 34;
        end
    endfunction

    reg signed [31:0] wx [0:3];
    reg signed [31:0] wy [0:3];
    // Evaluate the kernel weights at elaboration time. Assigning them from
    // an initial block made Vivado build the 64-bit polynomial in hardware
    // (4.1k LUT, WNS -2.09 ns); localparams keep them real constants.
    localparam signed [31:0] WX0 = cub_w(FX[15:0], 0);
    localparam signed [31:0] WX1 = cub_w(FX[15:0], 1);
    localparam signed [31:0] WX2 = cub_w(FX[15:0], 2);
    localparam signed [31:0] WX3 = cub_w(FX[15:0], 3);
    localparam signed [31:0] WY0 = cub_w(FY[15:0], 0);
    localparam signed [31:0] WY1 = cub_w(FY[15:0], 1);
    localparam signed [31:0] WY2 = cub_w(FY[15:0], 2);
    localparam signed [31:0] WY3 = cub_w(FY[15:0], 3);
    reg signed [63:0] wmul;
    reg signed [39:0] wsel;
    reg signed [63:0] prod;
    reg signed [63:0] q;
    reg signed [63:0] acc;
    reg signed [2:0] row, col, nrow, ncol;
    reg signed [11:0] bx, by;
    reg [2:0]  state;
    reg [17:0] raddr;
    reg [15:0] pdata;

    function [9:0] clampx;
        input integer v;
        begin
            if (v < 0) clampx = 0;
            else if (v >= W) clampx = W - 1;
            else clampx = v[9:0];
        end
    endfunction
    function [8:0] clampy;
        input integer v;
        begin
            if (v < 0) clampy = 0;
            else if (v >= H) clampy = H - 1;
            else clampy = v[8:0];
        end
    endfunction

    initial begin
        wx[0] = WX0; wx[1] = WX1; wx[2] = WX2; wx[3] = WX3;
        wy[0] = WY0; wy[1] = WY1; wy[2] = WY2; wy[3] = WY3;
    end

    always @(posedge clk) pdata <= img[raddr];

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state <= 0; out_valid <= 0; out_data <= 0; out_x <= 0; out_y <= 0;
            done <= 0; acc <= 0; prod <= 0; row <= 0; col <= 0;
            bx <= 0; by <= 0; raddr <= 0; wsel <= 0; wmul <= 0;
        end else if (pause) begin
            out_valid <= 0;
        end else begin
            out_valid <= 0;
            done <= 0;
            case (state)
                0: if (start) begin
                    out_x <= 0; out_y <= 0; row <= 0; col <= 0; acc <= 0;
                    state <= 1;
                end
                1: begin
                    bx <= out_x + IX - 1;
                    by <= out_y + IY - 1;
                    row <= 0;
                    col <= 0;
                    raddr <= clampy(out_y + IY - 1) * W + clampx(out_x + IX - 1);
                    state <= 2;
                end
                2: begin
                    state <= 3;
                end
                3: begin
                    wmul = wx[col] * wy[row];
                    wsel = wmul >>> 16;
                    prod = wsel * $signed({1'b0, pdata});
                    acc <= acc + prod;
                    if (col == 3) begin
                        ncol = 0;
                        if (row == 3) nrow = 0;
                        else nrow = row + 1;
                    end else begin
                        ncol = col + 1;
                        nrow = row;
                    end
                    if (row == 3 && col == 3) begin
                        state <= 4;
                    end else begin
                        row <= nrow;
                        col <= ncol;
                        raddr <= clampy(by + nrow) * W + clampx(bx + ncol);
                        state <= 2;
                    end
                end
                4: begin
                    q = (acc + 64'sd32768) >>> 16;
                    if (q < 0)
                        out_data <= 16'd0;
                    else if (q > 64'sd65535)
                        out_data <= 16'hFFFF;
                    else
                        out_data <= q[15:0];
                    out_valid <= 1;
                    state <= 5;
                end
                5: begin
                    out_valid <= 0;
                    if (out_x == W - 1) begin
                        out_x <= 0;
                        if (out_y == H - 1) begin
                            done <= 1;
                            state <= 0;
                        end else begin
                            out_y <= out_y + 1;
                            acc <= 0;
                            state <= 1;
                        end
                    end else begin
                        out_x <= out_x + 1;
                        acc <= 0;
                        state <= 1;
                    end
                end
            endcase
        end
    end
endmodule
