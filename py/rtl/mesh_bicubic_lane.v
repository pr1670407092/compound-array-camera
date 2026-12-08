`timescale 1ns/1ps
// NX x NY Q8.8 mesh nodes -> per-pixel Q8.8 source coordinate -> 16-tap
// Keys cubic a=-0.75.  The 8-bit coordinate phase indexes a Q16 weight ROM.
//
// Resolution parameters match mesh_bilinear_lane.v (frozen rule in
// py/golden/scaling.py).  Demo 512x256 defaults are bit-identical; the phase
// is a Q8.8 fraction and therefore resolution-independent.
module mesh_bicubic_lane #(
    parameter integer W = 512,
    parameter integer H = 256,
    parameter integer NX = 33,
    parameter integer NY = NX,
    parameter integer SHIFT_X = $clog2(W / (NX - 1)),
    parameter integer SHIFT_Y = $clog2(H / (NY - 1)),
    parameter integer XW = $clog2(W) + 1,
    parameter integer YW = $clog2(H) + 1,
    parameter integer AW = $clog2(W * H) + 1,
    parameter integer NW = $clog2(NX * NY),
    parameter         SRC_FILE = "lane.mem",
    parameter         SX_FILE = "sx33.mem",
    parameter         SY_FILE = "sy33.mem",
    parameter         W0_FILE = "mb_w0.mem",
    parameter         W1_FILE = "mb_w1.mem",
    parameter         W2_FILE = "mb_w2.mem",
    parameter         W3_FILE = "mb_w3.mem"
)(
    input  wire        clk,
    input  wire        rst_n,
    input  wire        start,
    output reg         out_valid,
    output reg  [15:0] out_data,
    output reg  [XW-1:0] out_x,
    output reg  [YW-1:0] out_y,
    output reg         done
);
    localparam integer GXW = $clog2(NX);
    localparam integer GYW = $clog2(NY);
    (* rom_style = "block", ram_style = "block" *) reg [15:0] img [0:W*H-1];
    (* rom_style = "block", ram_style = "block" *) reg signed [23:0] sxq [0:NX*NY-1];
    (* rom_style = "block", ram_style = "block" *) reg signed [23:0] syq [0:NX*NY-1];
    (* rom_style = "block", ram_style = "block" *) reg signed [31:0] w0t [0:255];
    (* rom_style = "block", ram_style = "block" *) reg signed [31:0] w1t [0:255];
    (* rom_style = "block", ram_style = "block" *) reg signed [31:0] w2t [0:255];
    (* rom_style = "block", ram_style = "block" *) reg signed [31:0] w3t [0:255];
    initial begin
        $readmemh(SRC_FILE, img);
        $readmemh(SX_FILE, sxq);
        $readmemh(SY_FILE, syq);
        $readmemh(W0_FILE, w0t);
        $readmemh(W1_FILE, w1t);
        $readmemh(W2_FILE, w2t);
        $readmemh(W3_FILE, w3t);
    end

    reg [3:0]  state;
    reg signed [2:0] row, col;
    reg [SHIFT_X-1:0] gxf;
    reg [SHIFT_Y-1:0] gyf;
    reg [NW-1:0] a00, a01, a10, a11;
    reg signed [23:0] sx00_r, sx01_r, sx10_r, sx11_r;
    reg signed [23:0] sy00_r, sy01_r, sy10_r, sy11_r;
    reg signed [39:0] sx_q_r, sy_q_r;
    reg [7:0]  wax, way;
    reg signed [31:0] wx0_r, wx1_r, wx2_r, wx3_r;
    reg signed [31:0] wy0_r, wy1_r, wy2_r, wy3_r;
    reg signed [31:0] bx_r, by_r;
    reg [AW-1:0] raddr;
    reg [15:0] pdata;
    reg signed [63:0] acc;

    // Node-table interpolation (same arithmetic as mesh_bilinear_lane.v).
    wire [GXW-1:0] gx_c = out_x >> SHIFT_X;
    wire [GYW-1:0] gy_c = out_y >> SHIFT_Y;
    wire [SHIFT_X-1:0] fx_c = out_x[SHIFT_X-1:0];
    wire [SHIFT_Y-1:0] fy_c = out_y[SHIFT_Y-1:0];
    wire [NW-1:0] a00_c = gy_c * NX + gx_c;
    wire [NW-1:0] a01_c = gy_c * NX + gx_c + 1;
    wire [NW-1:0] a10_c = (gy_c + 1) * NX + gx_c;
    wire [NW-1:0] a11_c = (gy_c + 1) * NX + gx_c + 1;

    wire signed [31:0] fx_s = gxf;
    wire signed [31:0] fy_s = gyf;
    wire signed [31:0] wx_s = (1 << SHIFT_X) - fx_s;
    wire signed [31:0] wy_s = (1 << SHIFT_Y) - fy_s;
    wire signed [39:0] sx_top = sx00_r * wx_s + sx01_r * fx_s;
    wire signed [39:0] sx_bot = sx10_r * wx_s + sx11_r * fx_s;
    wire signed [39:0] sxc = (sx_top * wy_s + sx_bot * fy_s) >>> (SHIFT_X + SHIFT_Y);
    wire signed [39:0] sy_top = sy00_r * wx_s + sy01_r * fx_s;
    wire signed [39:0] sy_bot = sy10_r * wx_s + sy11_r * fx_s;
    wire signed [39:0] syc = (sy_top * wy_s + sy_bot * fy_s) >>> (SHIFT_X + SHIFT_Y);

    // Per-tap cubic weights selected from the four phase-ROM outputs.
    wire signed [31:0] wcol = (col == 0) ? wx0_r :
                              (col == 1) ? wx1_r :
                              (col == 2) ? wx2_r : wx3_r;
    wire signed [31:0] wrow = (row == 0) ? wy0_r :
                              (row == 1) ? wy1_r :
                              (row == 2) ? wy2_r : wy3_r;
    wire signed [63:0] wmul_c = wcol * wrow;
    wire signed [39:0] wsel_c = wmul_c >>> 16;
    wire signed [63:0] prod_c = wsel_c * $signed({1'b0, pdata});

    function [XW-1:0] clampx;
        input signed [31:0] v;
        begin
            if (v < 0) clampx = 0;
            else if (v > W - 1) clampx = W - 1;
            else clampx = v[XW-1:0];
        end
    endfunction
    function [YW-1:0] clampy;
        input signed [31:0] v;
        begin
            if (v < 0) clampy = 0;
            else if (v > H - 1) clampy = H - 1;
            else clampy = v[YW-1:0];
        end
    endfunction

    // Synchronous node and weight reads.
    always @(posedge clk) begin
        sx00_r <= sxq[a00];
        sx01_r <= sxq[a01];
        sx10_r <= sxq[a10];
        sx11_r <= sxq[a11];
        sy00_r <= syq[a00];
        sy01_r <= syq[a01];
        sy10_r <= syq[a10];
        sy11_r <= syq[a11];
        wx0_r <= w0t[wax];
        wx1_r <= w1t[wax];
        wx2_r <= w2t[wax];
        wx3_r <= w3t[wax];
        wy0_r <= w0t[way];
        wy1_r <= w1t[way];
        wy2_r <= w2t[way];
        wy3_r <= w3t[way];
    end

    always @(posedge clk) pdata <= img[raddr];

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state <= 0; out_valid <= 0; out_data <= 0; out_x <= 0; out_y <= 0;
            done <= 0; row <= 0; col <= 0;
            gxf <= 0; gyf <= 0;
            a00 <= 0; a01 <= 0; a10 <= 0; a11 <= 0;
            sx_q_r <= 0; sy_q_r <= 0; wax <= 0; way <= 0;
            bx_r <= 0; by_r <= 0; raddr <= 0; acc <= 0;
        end else begin
            out_valid <= 0;
            done <= 0;
            case (state)
                0: if (start) begin
                    out_x <= 0; out_y <= 0; row <= 0; col <= 0;
                    acc <= 0;
                    state <= 1;
                end
                1: begin
                    gxf <= fx_c;
                    gyf <= fy_c;
                    a00 <= a00_c;
                    a01 <= a01_c;
                    a10 <= a10_c;
                    a11 <= a11_c;
                    state <= 2;
                end
                2: begin
                    state <= 3;
                end
                3: begin
                    sx_q_r <= sxc;
                    sy_q_r <= syc;
                    wax <= sxc[7:0];
                    way <= syc[7:0];
                    state <= 4;
                end
                4: begin
                    bx_r <= (sx_q_r >>> 8) - 1;
                    by_r <= (sy_q_r >>> 8) - 1;
                    state <= 5;
                end
                5: begin
                    row <= 0;
                    col <= 0;
                    acc <= 0;
                    raddr <= clampy(by_r) * W + clampx(bx_r);
                    state <= 6;
                end
                6: begin
                    state <= 7;
                end
                7: begin
                    acc <= acc + prod_c;
                    if (row == 3 && col == 3) begin
                        row <= 0;
                        col <= 0;
                        state <= 8;
                    end else begin
                        if (col == 3) begin
                            col <= 0;
                            row <= row + 1;
                            raddr <= clampy(by_r + row + 1) * W + clampx(bx_r);
                        end else begin
                            col <= col + 1;
                            raddr <= clampy(by_r + row) * W + clampx(bx_r + col + 1);
                        end
                        state <= 6;
                    end
                end
                8: begin
                    if (acc < 0)
                        out_data <= 16'd0;
                    else if (((acc + 32768) >>> 16) > 65535)
                        out_data <= 16'hFFFF;
                    else
                        out_data <= (acc + 32768) >>> 16;
                    out_valid <= 1;
                    state <= 9;
                end
                9: begin
                    out_valid <= 0;
                    if (out_x == W - 1) begin
                        out_x <= 0;
                        if (out_y == H - 1) begin
                            done <= 1;
                            state <= 0;
                        end else begin
                            out_y <= out_y + 1;
                            state <= 1;
                        end
                    end else begin
                        out_x <= out_x + 1;
                        state <= 1;
                    end
                end
                default: state <= 0;
            endcase
        end
    end
endmodule
