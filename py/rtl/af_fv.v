`timescale 1ns/1ps
// Focus-value core: Tenengrad / Laplacian / Brenner / Tenengrad-L1.
// ROI is programmable; sums are 56-bit so a full-contrast 256x256 ROI cannot
// overflow (the 40/48-bit variants in the early draft could).
module af_fv #(
    parameter integer W = 128,
    parameter integer H = 128
)(
    input  wire        clk,
    input  wire        rst_n,
    input  wire        in_valid,
    input  wire [15:0] in_data,
    input  wire        in_sof,
    input  wire        in_eol,
    input  wire [1:0]  metric,       // 0 Tenengrad, 1 Laplacian, 2 Brenner, 3 Tenengrad-L1
    input  wire [9:0]  roi_x0,
    input  wire [8:0]  roi_y0,
    input  wire [9:0]  roi_w,
    input  wire [8:0]  roi_h,
    input  wire        frame_end,
    output reg  [55:0] sum_fv,
    output reg  [39:0] sum_y,
    output reg  signed [39:0] sum_lap,
    output reg  [23:0] count,
    output reg         done,
    output wire        win_valid,
    output wire [9:0]  win_x,
    output wire [8:0]  win_y
);
    wire [15:0] w00, w01, w02, w10, w11, w12, w20, w21, w22;
    win3x3 #(.W(W), .H(H)) u_win (
        .clk(clk), .rst_n(rst_n), .in_valid(in_valid), .in_data(in_data),
        .in_sof(in_sof), .in_eol(in_eol),
        .out_valid(win_valid), .w00(w00), .w01(w01), .w02(w02),
        .w10(w10), .w11(w11), .w12(w12), .w20(w20), .w21(w21), .w22(w22),
        .out_x(win_x), .out_y(win_y)
    );

    wire signed [19:0] gx = ($signed({4'd0, w02}) + $signed({3'd0, w12, 1'b0}) + $signed({4'd0, w22}))
                          - ($signed({4'd0, w00}) + $signed({3'd0, w10, 1'b0}) + $signed({4'd0, w20}));
    wire signed [19:0] gy = ($signed({4'd0, w20}) + $signed({3'd0, w21, 1'b0}) + $signed({4'd0, w22}))
                          - ($signed({4'd0, w00}) + $signed({3'd0, w01, 1'b0}) + $signed({4'd0, w02}));
    wire signed [19:0] lap = $signed({4'd0, w01}) + $signed({4'd0, w10}) + $signed({4'd0, w12}) + $signed({4'd0, w21})
                           - $signed({2'd0, w11, 2'b00});
    wire signed [19:0] br = $signed({4'd0, w12}) - $signed({4'd0, w10});

    wire signed [39:0] gx2 = gx * gx;
    wire signed [39:0] gy2 = gy * gy;
    wire signed [39:0] lap2 = lap * lap;
    wire signed [39:0] br2 = br * br;
    wire [39:0] ten = gx2 + gy2;
    wire [19:0] l1 = (gx[19] ? -gx : gx) + (gy[19] ? -gy : gy);

    reg [39:0] sel;
    always @* begin
        case (metric)
            2'd0: sel = ten;
            2'd1: sel = lap2;
            2'd2: sel = br2;
            default: sel = {20'd0, l1};
        endcase
    end

    wire in_roi = win_valid &&
                  (win_x >= roi_x0) && (win_x < roi_x0 + roi_w) &&
                  (win_y >= roi_y0) && (win_y < roi_y0 + roi_h);

    reg [55:0] acc_fv;
    reg [39:0] acc_y;
    reg signed [39:0] acc_lap;
    reg [23:0] cnt;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            sum_fv <= 0; sum_y <= 0; sum_lap <= 0; count <= 0; done <= 0;
            acc_fv <= 0; acc_y <= 0; acc_lap <= 0; cnt <= 0;
        end else begin
            done <= 0;
            if (in_roi) begin
                acc_fv <= acc_fv + sel;
                acc_y <= acc_y + w11;
                acc_lap <= acc_lap + lap;
                cnt <= cnt + 1;
            end
            if (frame_end) begin
                sum_fv <= acc_fv;
                sum_y <= acc_y;
                sum_lap <= acc_lap;
                count <= cnt;
                acc_fv <= 0; acc_y <= 0; acc_lap <= 0; cnt <= 0;
                done <= 1;
            end
        end
    end
endmodule
