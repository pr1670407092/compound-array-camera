`timescale 1ns/1ps
// Self-checking testbench for stages 3-4 on a synthetic stitched frame.
// A 3x3 moving target rides on a slowly varying background; after the
// IIR warm-up, at least one ROI must land near the target.
module tb_downstream;
    localparam integer W = 192;
    localparam integer H = 96;
    localparam integer NFRAMES = 12;
    localparam integer WARMUP = 8;
    localparam integer FIRST_SCORE_FRAME = 9;
    localparam integer TX0 = 80;
    localparam integer TY = 48;

    reg clk, rst_n;
    reg in_valid;
    reg [15:0] in_data;
    reg [9:0] in_x;
    reg [8:0] in_y;
    reg frame_end;

    wire roi_frame_valid;
    wire [15:0] roi_count;
    wire [8:0] roi0_x, roi1_x, roi2_x, roi3_x;
    wire [7:0] roi0_y, roi1_y, roi2_y, roi3_y;
    wire signed [26:0] roi0_score, roi1_score, roi2_score, roi3_score;
    wire               roi_pack_done;
    wire [31:0]        roi_pack_crc;
    wire [3:0]         roi_pack_n;
    integer            pack_seen = 0;

    downstream_top #(
        .W(W), .H(H), .ALPHA_NUM(13), .ALPHA_SHIFT(8), .WARMUP_FRAMES(WARMUP),
        .FIRST_SCORE_FRAME(FIRST_SCORE_FRAME),
        .THRESH(27'sd150)
    ) dut (
        .clk(clk), .rst_n(rst_n),
        .in_valid(in_valid), .in_data(in_data), .in_x(in_x), .in_y(in_y),
        .frame_end(frame_end),
        .roi_frame_valid(roi_frame_valid), .roi_count(roi_count),
        .roi0_x(roi0_x), .roi0_y(roi0_y), .roi0_score(roi0_score),
        .roi1_x(roi1_x), .roi1_y(roi1_y), .roi1_score(roi1_score),
        .roi2_x(roi2_x), .roi2_y(roi2_y), .roi2_score(roi2_score),
        .roi3_x(roi3_x), .roi3_y(roi3_y), .roi3_score(roi3_score),
        .roi_pack_done(roi_pack_done), .roi_pack_crc(roi_pack_crc),
        .roi_pack_n(roi_pack_n)
    );

    integer fx, fy, fr, dx, dy, hits, frame_hits, wait_k;
    integer max_bg, max_mf, ccl_seen;

    always #10 clk = ~clk;

    always @(posedge clk) begin
        if (dut.u_bg.out_valid && (dut.u_bg.out_score > max_bg)) max_bg <= dut.u_bg.out_score;
        if (dut.u_mf.out_valid && (dut.u_mf.out_score > max_mf)) max_mf <= dut.u_mf.out_score;
        if (roi_frame_valid) ccl_seen <= ccl_seen + 1;
        if (roi_pack_done) begin
            pack_seen <= pack_seen + 1;
            $display("roi_pack: frame_id=%0d n=%0d crc=%h",
                     dut.roi_pack_frame_id, roi_pack_n, roi_pack_crc);
        end
    end
    integer tx, ty;
    reg [15:0] bg, tgt;

    task automatic drive_frame(input integer frame_no);
        begin
            tx = TX0 + frame_no * 2;
            ty = TY;
            for (fy = 0; fy < H; fy = fy + 1) begin
                for (fx = 0; fx < W; fx = fx + 1) begin
                    @(negedge clk);
                    bg = 16'd2000 + ((fx * 3 + fy * 5) & 16'd63);
                    tgt = 16'd0;
                    dx = fx - tx;
                    dy = fy - ty;
                    if (dx >= -1 && dx <= 1 && dy >= -1 && dy <= 1) begin
                        if (dx == 0 && dy == 0) tgt = 16'd4000;
                        else if (dx == 0 || dy == 0) tgt = 16'd2000;
                        else tgt = 16'd1000;
                    end
                    in_valid = 1'b1;
                    in_data = bg + tgt;
                    in_x = fx[9:0];
                    in_y = fy[8:0];
                    frame_end = (fx == W-1) && (fy == H-1);
                end
            end
            @(negedge clk);
            in_valid = 1'b0;
            frame_end = 1'b0;
        end
    endtask

    initial begin
        clk = 1'b0; rst_n = 1'b0;
        in_valid = 1'b0; in_data = 16'd0; in_x = 10'd0; in_y = 9'd0; frame_end = 1'b0;
        hits = 0;
        repeat (5) @(negedge clk);
        rst_n = 1'b1;
        repeat (5) @(negedge clk);

        for (fr = 0; fr < NFRAMES; fr = fr + 1) begin
            max_bg = 0; max_mf = 0; ccl_seen = 0;
            drive_frame(fr);
            // Wait for the downstream frame pulse.
            frame_hits = 0;
            for (wait_k = 0; wait_k < 5000; wait_k = wait_k + 1) begin
                @(posedge clk);
                if (roi_frame_valid) begin
                    $display("frame %0d: roi_count=%0d max_bg=%0d max_mf=%0d ccl=%0d frame_count=%0d rois=(%0d,%0d) (%0d,%0d) (%0d,%0d) (%0d,%0d)",
                             fr, roi_count, max_bg, max_mf, ccl_seen, dut.u_bg.frame_count,
                             roi0_x, roi0_y, roi1_x, roi1_y, roi2_x, roi2_y, roi3_x, roi3_y);
                    if (fr >= FIRST_SCORE_FRAME) begin
                        if ((roi0_x >= (tx/2-3)) && (roi0_x <= (tx/2+3)) &&
                            (roi0_y >= (ty/2-3)) && (roi0_y <= (ty/2+3))) frame_hits = frame_hits + 1;
                        if ((roi1_x >= (tx/2-3)) && (roi1_x <= (tx/2+3)) &&
                            (roi1_y >= (ty/2-3)) && (roi1_y <= (ty/2+3))) frame_hits = frame_hits + 1;
                        if ((roi2_x >= (tx/2-3)) && (roi2_x <= (tx/2+3)) &&
                            (roi2_y >= (ty/2-3)) && (roi2_y <= (ty/2+3))) frame_hits = frame_hits + 1;
                        if ((roi3_x >= (tx/2-3)) && (roi3_x <= (tx/2+3)) &&
                            (roi3_y >= (ty/2-3)) && (roi3_y <= (ty/2+3))) frame_hits = frame_hits + 1;
                    end
                end
            end
            if (frame_hits > 0) hits = hits + 1;
        end

        if (hits > 0) $display("QPASS: %0d frames with an ROI near the target", hits);
        else          $display("QFAIL: no ROI near the target");
        if (pack_seen == 0) $display("QFAIL: ROI packager never finished");
        else $display("QPASS: ROI packager finished %0d times", pack_seen);
        $finish;
    end
endmodule
