`timescale 1ns/1ps
// Mesh LUT (NX x NY source coordinates, Q8.8) + bilinear resample.
// One output pixel per 4 source reads; aligned lane output.
//
// Resolution parameters (frozen rule in py/golden/scaling.py):
//   NX/NY nodes at 2^SHIFT_X / 2^SHIFT_Y px spacing.
//   Demo 512x256: NX=NY=33, SHIFT_X=4, SHIFT_Y=3 (defaults, bit-identical).
//   1024x512: NX=NY=33, SHIFT_X=5, SHIFT_Y=4.  4096: NX=NY=65, SHIFT=6/6.
module mesh_bilinear_lane #(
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
    parameter         SX_FILE = "mesh_sx.mem",
    parameter         SY_FILE = "mesh_sy.mem"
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
    initial begin
        $readmemh(SRC_FILE, img);
        $readmemh(SX_FILE, sxq);
        $readmemh(SY_FILE, syq);
    end

    reg [SHIFT_X-1:0] fx_r;
    reg [SHIFT_Y-1:0] fy_r;
    reg [3:0]  state;
    reg [1:0]  tap;
    reg [NW-1:0] a00, a01, a10, a11;
    reg signed [23:0] sx00_r, sx01_r, sx10_r, sx11_r;
    reg signed [23:0] sy00_r, sy01_r, sy10_r, sy11_r;
    reg signed [39:0] sx_q_r, sy_q_r;
    reg [XW-1:0] sx;
    reg [YW-1:0] sy;
    reg [7:0]  ffx, ffy;
    reg [15:0] p00, p01, p10, p11;
    reg [AW-1:0] raddr;
    reg [15:0] pdata;
    reg [31:0] top, bot;
    reg [39:0] acc;

    // Nodes sit at 2^SHIFT_X / 2^SHIFT_Y spacing and the last interval closes
    // exactly at the frame edge (x=W-1 -> gx=W/2^SHIFT_X-1, fx=fxmax).
    wire [GXW-1:0] gx_c = out_x >> SHIFT_X;
    wire [GYW-1:0] gy_c = out_y >> SHIFT_Y;
    wire [SHIFT_X-1:0] fx_c = out_x[SHIFT_X-1:0];
    wire [SHIFT_Y-1:0] fy_c = out_y[SHIFT_Y-1:0];
    wire [NW-1:0] a00_c = gy_c * NX + gx_c;
    wire [NW-1:0] a01_c = gy_c * NX + gx_c + 1;
    wire [NW-1:0] a10_c = (gy_c + 1) * NX + gx_c;
    wire [NW-1:0] a11_c = (gy_c + 1) * NX + gx_c + 1;

    // Q_SHIFT_X horizontal, Q_SHIFT_Y vertical; signed weights force sign
    // extension.
    wire signed [31:0] fx_s = fx_r;
    wire signed [31:0] fy_s = fy_r;
    wire signed [31:0] wx_s = (1 << SHIFT_X) - fx_s;
    wire signed [31:0] wy_s = (1 << SHIFT_Y) - fy_s;
    wire signed [39:0] sx_top = sx00_r * wx_s + sx01_r * fx_s;
    wire signed [39:0] sx_bot = sx10_r * wx_s + sx11_r * fx_s;
    wire signed [39:0] sx_q = (sx_top * wy_s + sx_bot * fy_s) >>> (SHIFT_X + SHIFT_Y);
    wire signed [39:0] sy_top = sy00_r * wx_s + sy01_r * fx_s;
    wire signed [39:0] sy_bot = sy10_r * wx_s + sy11_r * fx_s;
    wire signed [39:0] sy_q = (sy_top * wy_s + sy_bot * fy_s) >>> (SHIFT_X + SHIFT_Y);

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

    // Synchronous node ROM reads: address and data are both registered, which
    // breaks the deep combinational ROM-to-multiplier path.
    always @(posedge clk) begin
        sx00_r <= sxq[a00];
        sx01_r <= sxq[a01];
        sx10_r <= sxq[a10];
        sx11_r <= sxq[a11];
        sy00_r <= syq[a00];
        sy01_r <= syq[a01];
        sy10_r <= syq[a10];
        sy11_r <= syq[a11];
    end

    always @(posedge clk) pdata <= img[raddr];

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state <= 0; out_valid <= 0; out_data <= 0; out_x <= 0; out_y <= 0;
            done <= 0; tap <= 0; sx <= 0; sy <= 0; raddr <= 0;
            fx_r <= 0; fy_r <= 0;
            a00 <= 0; a01 <= 0; a10 <= 0; a11 <= 0;
            sx_q_r <= 0; sy_q_r <= 0; ffx <= 0; ffy <= 0;
            top <= 0; bot <= 0; acc <= 0; p00 <= 0; p01 <= 0; p10 <= 0; p11 <= 0;
        end else begin
            out_valid <= 0;
            done <= 0;
            case (state)
                0: if (start) begin
                    out_x <= 0; out_y <= 0; tap <= 0;
                    state <= 1;
                end
                1: begin
                    fx_r <= fx_c;
                    fy_r <= fy_c;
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
                    sx_q_r <= sx_q;
                    sy_q_r <= sy_q;
                    ffx <= sx_q[7:0];
                    ffy <= sy_q[7:0];
                    state <= 4;
                end
                4: begin
                    sx <= clampx(sx_q_r >>> 8);
                    sy <= clampy(sy_q_r >>> 8);
                    raddr <= clampy(sy_q_r >>> 8) * W + clampx(sx_q_r >>> 8);
                    tap <= 0;
                    state <= 5;
                end
                5: begin
                    state <= 6;
                end
                6: begin
                    case (tap)
                        0: p00 <= pdata;
                        1: p01 <= pdata;
                        2: p10 <= pdata;
                        default: p11 <= pdata;
                    endcase
                    if (tap == 3) begin
                        tap <= 0;
                        state <= 7;
                    end else begin
                        tap <= tap + 1;
                        raddr <= clampy(sy + ((tap + 1) >> 1)) * W
                               + clampx(sx + ((tap + 1) & 1));
                        state <= 5;
                    end
                end
                7: begin
                    top = p00 * (256 - ffx) + p01 * ffx;
                    bot = p10 * (256 - ffx) + p11 * ffx;
                    acc = (top * (256 - ffy) + bot * ffy + 32768) >>> 16;
                    out_data <= (acc > 65535) ? 16'hFFFF : acc[15:0];
                    out_valid <= 1;
                    state <= 8;
                end
                8: begin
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
            endcase
        end
    end
endmodule
