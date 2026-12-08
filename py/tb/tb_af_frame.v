`timescale 1ns/1ps
// S1-D: 10-frame AF window check through the 2x2 luma prefilter, on a lane
// whose frame is one row shorter than the win3x3 line-buffer depth (511x255
// into H=256, modelled as 31x15 into H=16).  The prefilter turns the frame
// into 15x7 and af_fv's win3x3 into 14x6.  Without in_sof frame sync the ROI
// phase drifts one row per frame; with it every frame must produce the same
// ROI count and FV sums.
module tb_af_frame;
    localparam integer W = 32;
    localparam integer H = 16;
    localparam integer RW = 31;      // BPC/NUC crop: W-1 columns
    localparam integer RH = 15;      // BPC/NUC crop: H-1 rows
    localparam integer ROI_X0 = 4;   // centred max square in win3x3 outputs
    localparam integer ROI_Y0 = 0;
    localparam integer ROI_W = 6;
    localparam integer ROI_H = 6;
    localparam integer FRAMES = 10;

    reg clk = 0;
    reg rst_n = 0;
    reg in_valid = 0;
    reg [15:0] in_data = 0;
    reg in_sof = 0, in_eol = 0, frame_end = 0;

    wire pre_valid;
    wire [15:0] pre_data;
    wire pre_sof, pre_eol;
    af_luma2x2 #(.W(W), .EOL_AT(RW - 1)) u_pre (
        .clk(clk), .rst_n(rst_n), .in_valid(in_valid), .in_data(in_data),
        .in_sof(in_sof), .in_eol(in_eol),
        .out_valid(pre_valid), .out_data(pre_data),
        .out_sof(pre_sof), .out_eol(pre_eol)
    );

    wire [55:0] sum_fv;
    wire [39:0] sum_y;
    wire signed [39:0] sum_lap;
    wire [23:0] count;
    wire done, win_valid;
    wire [9:0] win_x;
    wire [8:0] win_y;

    af_fv #(.W(W), .H(H)) dut (
        .clk(clk), .rst_n(rst_n), .in_valid(pre_valid), .in_data(pre_data),
        .in_sof(pre_sof), .in_eol(pre_eol), .metric(2'd0),
        .roi_x0(ROI_X0), .roi_y0(ROI_Y0), .roi_w(ROI_W), .roi_h(ROI_H),
        .frame_end(frame_end), .sum_fv(sum_fv), .sum_y(sum_y), .sum_lap(sum_lap),
        .count(count), .done(done), .win_valid(win_valid),
        .win_x(win_x), .win_y(win_y)
    );

    always #5 clk = ~clk;

    function [15:0] pix(input integer r, input integer c);
        pix = 16'h0800 + (((r * 37 + c * 91) % 257) * 16'h0040);
    endfunction

    integer f, r, c, errors = 0;

    reg hit = 0;
    integer first_y = -1;
    integer first_in_y = -1;
    integer hits = 0;
    always @(posedge clk) begin
        if (in_sof && in_valid) begin
            hit <= 0;
            first_y <= -1;
            first_in_y <= -1;
            hits <= 0;
        end else if (win_valid && !hit &&
                     (win_x >= ROI_X0) && (win_x < ROI_X0 + ROI_W) &&
                     (win_y >= ROI_Y0) && (win_y < ROI_Y0 + ROI_H)) begin
            hit <= 1;
            first_y <= win_y;
            first_in_y <= r;
            hits <= hits + 1;
        end else if (win_valid &&
                     (win_x >= ROI_X0) && (win_x < ROI_X0 + ROI_W) &&
                     (win_y >= ROI_Y0) && (win_y < ROI_Y0 + ROI_H)) begin
            hits <= hits + 1;
        end
    end

    reg [55:0] s0;
    reg [39:0] y0v;
    reg [23:0] c0;
    integer fy0 = -1;
    integer fiy0 = -1;

    task run_frame(input integer idx);
        begin
            for (r = 0; r < RH; r = r + 1) begin
                for (c = 0; c < RW; c = c + 1) begin
                    in_valid <= 1;
                    in_data <= pix(r, c);
                    in_sof <= (r == 0) && (c == 0);
                    in_eol <= (c == RW - 1);
                    @(posedge clk);
                end
            end
            in_valid <= 0; in_sof <= 0; in_eol <= 0;
            repeat (12) @(posedge clk);
            #1;
            frame_end = 1;
            @(posedge clk);
            #1;
            frame_end = 0;
            $display("AF_FRAME %0d count=%0d sum=%0d sumy=%0d first_y=%0d first_in_y=%0d done=%b",
                     idx, count, sum_fv, sum_y, first_y, first_in_y, done);
            if (!done) begin
                errors = errors + 1;
                $display("AF_FRAME NO_DONE frame=%0d", idx);
            end
            if (count !== ROI_W * ROI_H) begin
                errors = errors + 1;
                $display("AF_FRAME COUNT frame=%0d got=%0d exp=%0d", idx, count, ROI_W * ROI_H);
            end
            if (idx == 0) begin
                s0 = sum_fv; y0v = sum_y; c0 = count; fy0 = first_y; fiy0 = first_in_y;
            end else begin
                if (sum_fv !== s0) begin
                    errors = errors + 1;
                    $display("AF_FRAME SUM frame=%0d got=%0d exp=%0d", idx, sum_fv, s0);
                end
                if (sum_y !== y0v) begin
                    errors = errors + 1;
                    $display("AF_FRAME SUMY frame=%0d got=%0d exp=%0d", idx, sum_y, y0v);
                end
                if (first_y !== fy0) begin
                    errors = errors + 1;
                    $display("AF_FRAME DRIFT frame=%0d first_y=%0d exp=%0d", idx, first_y, fy0);
                end
                if (first_in_y !== fiy0) begin
                    errors = errors + 1;
                    $display("AF_FRAME DRIFT_IN frame=%0d first_in_y=%0d exp=%0d", idx, first_in_y, fiy0);
                end
            end
        end
    endtask

    initial begin
        rst_n = 0;
        repeat (10) @(posedge clk);
        rst_n = 1;
        repeat (2) @(posedge clk);
        for (f = 0; f < FRAMES; f = f + 1) run_frame(f);
        if (errors == 0)
            $display("AF_FRAME_PASS frames=%0d count=%0d drift=0", FRAMES, c0);
        else
            $display("AF_FRAME_FAIL frames=%0d errors=%0d", FRAMES, errors);
        $finish;
    end
endmodule
