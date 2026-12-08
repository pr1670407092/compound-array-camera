`timescale 1ns/1ps
// Self-checking testbench for the run-based 8-connected CCL.
// Scene coordinates are half-resolution pixels.  The first two frames are
// driven back-to-back to exercise the double-banked resolver.
module tb_ccl;
    localparam integer W = 24;
    localparam integer H = 12;
    localparam integer MAX_RUNS = 32;
    localparam integer MAX_LABELS = 16;
    localparam integer FIFO_DEPTH = 64;

    reg clk, rst_n;
    reg in_valid;
    reg signed [26:0] in_score;
    reg [8:0] in_x;
    reg [7:0] in_y;

    wire out_valid;
    wire [15:0] out_count;
    wire [103:0] out_c0, out_c1, out_c2, out_c3;
    wire [103:0] out_c4, out_c5, out_c6, out_c7;
    wire out_overflow;

    integer errors = 0;
    integer res_seen = 0;

    // Captured results, so pulses during back-to-back driving are not lost.
    reg [15:0] cap_count [0:7];
    reg [103:0] cap_c0 [0:7];
    reg [103:0] cap_c1 [0:7];
    reg [103:0] cap_c2 [0:7];
    reg [103:0] cap_c3 [0:7];
    reg [103:0] cap_c4 [0:7];
    reg [103:0] cap_c5 [0:7];
    reg [103:0] cap_c6 [0:7];
    reg [103:0] cap_c7 [0:7];
    reg        cap_ov  [0:7];

`ifdef NETLIST
    ds_ccl dut (
        .clk(clk), .rst_n(rst_n),
        .in_valid(in_valid), .in_score(in_score), .in_x(in_x), .in_y(in_y),
        .out_valid(out_valid), .out_count(out_count),
        .out_c0(out_c0), .out_c1(out_c1), .out_c2(out_c2), .out_c3(out_c3),
        .out_c4(out_c4), .out_c5(out_c5), .out_c6(out_c6), .out_c7(out_c7),
        .out_overflow(out_overflow)
    );
`else
    ds_ccl #(
        .W(W), .H(H), .MAX_RUNS(MAX_RUNS), .MAX_LABELS(MAX_LABELS),
        .FIFO_DEPTH(FIFO_DEPTH), .THRESH(27'sd100), .N_ROI(8)
    ) dut (
        .clk(clk), .rst_n(rst_n),
        .in_valid(in_valid), .in_score(in_score), .in_x(in_x), .in_y(in_y),
        .out_valid(out_valid), .out_count(out_count),
        .out_c0(out_c0), .out_c1(out_c1), .out_c2(out_c2), .out_c3(out_c3),
        .out_c4(out_c4), .out_c5(out_c5), .out_c6(out_c6), .out_c7(out_c7),
        .out_overflow(out_overflow)
    );
`endif

    always #10 clk = ~clk;


    always @(posedge clk) begin
        if (out_valid) begin
            cap_count[res_seen] <= out_count;
            cap_c0[res_seen] <= out_c0;
            cap_c1[res_seen] <= out_c1;
            cap_c2[res_seen] <= out_c2;
            cap_c3[res_seen] <= out_c3;
            cap_c4[res_seen] <= out_c4;
            cap_c5[res_seen] <= out_c5;
            cap_c6[res_seen] <= out_c6;
            cap_c7[res_seen] <= out_c7;
            cap_ov[res_seen]  <= out_overflow;
            res_seen <= res_seen + 1;
        end
    end

    function signed [26:0] score_for;
        input integer fr;
        input integer x;
        input integer y;
        integer s;
        begin
            s = 0;
            if (fr == 0) begin
                // A: 3x3 block, peak 500 at (3,3).
                if ((x >= 2) && (x <= 4) && (y >= 2) && (y <= 4))
                    s = 200 + (x - 2) * 50 + (y - 2) * 30;
                if ((x == 3) && (y == 3))
                    s = 500;
                // B: diagonal-only chain, must be one 8-connected component.
                if ((x == 10) && (y == 2)) s = 300;
                if ((x == 11) && (y == 3)) s = 350;
                if ((x == 12) && (y == 4)) s = 400;
                // C: U shape, the row-7 run joins the two row-6 runs.
                if ((y == 6) && (((x >= 2) && (x <= 3)) ||
                                 ((x >= 6) && (x <= 7)))) s = 220;
                if ((y == 7) && (x >= 2) && (x <= 7)) s = 250;
                if ((x == 7) && (y == 7)) s = 300;
                // D: single pixel, strongest.
                if ((x == 20) && (y == 9)) s = 600;
                // E: isolated pair on row 0.
                if ((y == 0) && ((x == 16) || (x == 17))) s = 200;
                // F: border pair on the last row.
                if ((y == 11) && ((x == 0) || (x == 1))) s = 150;
                // G: one wide row-2 run overlaps two row-3 runs.
                if ((y == 2) && (x >= 14) && (x <= 20)) s = 260;
                if ((y == 2) && (x == 17)) s = 280;
                if ((y == 3) && (((x >= 14) && (x <= 15)) ||
                                 ((x >= 18) && (x <= 19)))) s = 270;
            end else if (fr == 1) begin
                if ((x >= 5) && (x <= 6) && (y >= 5) && (y <= 6)) s = 700;
            end else if (fr == 3) begin
                // 20 isolated single-pixel components: 16 labels must
                // overflow and flag.
                if ((y == 0) && ((x % 2) == 0)) s = 400;
                if ((y == 4) && ((x % 2) == 0) && (x <= 14)) s = 400;
            end
            score_for = s;
        end
    endfunction

    task automatic drive_frame(input integer fr);
        integer fx, fy;
        begin
            for (fy = 0; fy < H; fy = fy + 1) begin
                for (fx = 0; fx < W; fx = fx + 1) begin
                    @(negedge clk);
                    in_valid = 1'b1;
                    in_score = score_for(fr, fx, fy);
                    in_x = fx[8:0];
                    in_y = fy[7:0];
                end
            end
        end
    endtask

    task automatic stop_input;
        begin
            @(negedge clk);
            in_valid = 1'b0;
            in_score = 27'sd0;
        end
    endtask

    task automatic wait_result(input integer idx, input integer limit);
        integer k;
        begin
            k = 0;
            while ((res_seen <= idx) && (k < limit)) begin
                @(posedge clk);
                k = k + 1;
            end
            if (res_seen <= idx) begin
                errors = errors + 1;
                $display("QFAIL: timeout waiting for result %0d (seen=%0d)", idx, res_seen);
            end
        end
    endtask

    task automatic check_count(input integer idx, input [15:0] exp, input exp_ov);
        begin
            if (cap_count[idx] !== exp) begin
                errors = errors + 1;
                $display("QFAIL: result %0d count=%0d expected %0d", idx, cap_count[idx], exp);
            end
            if (cap_ov[idx] !== exp_ov) begin
                errors = errors + 1;
                $display("QFAIL: result %0d overflow=%0d expected %0d", idx, cap_ov[idx], exp_ov);
            end
        end
    endtask

    task automatic check_comp(
        input integer idx,
        input integer slot,
        input [103:0] rec,
        input signed [26:0] ep,
        input [8:0] ex0, ex1,
        input [7:0] ey0, ey1,
        input [17:0] ea
    );
        reg signed [26:0] p;
        reg [8:0] x0, x1;
        reg [7:0] y0, y1;
        reg [12:0] cx, cy;
        reg [17:0] a;
        begin
            p  = rec[26:0];
            x0 = rec[35:27];
            x1 = rec[44:36];
            y0 = rec[52:45];
            y1 = rec[60:53];
            a  = rec[78:61];
            cx = rec[91:79];
            cy = rec[103:92];
            if ((p !== ep) || (x0 !== ex0) || (x1 !== ex1) ||
                (y0 !== ey0) || (y1 !== ey1) || (a !== ea) ||
                (cx[12:4] < x0) || (cx[12:4] > x1) ||
                (cy[11:4] < y0) || (cy[11:4] > y1)) begin
                errors = errors + 1;
                $display("QFAIL: result %0d slot %0d peak=%0d bbox=(%0d,%0d)-(%0d,%0d) area=%0d centroid=(%0d,%0d), expected peak=%0d bbox=(%0d,%0d)-(%0d,%0d) area=%0d",
                         idx, slot, p, x0, y0, x1, y1, a, cx, cy,
                         ep, ex0, ey0, ex1, ey1, ea);
            end
        end
    endtask

    initial begin
        clk = 1'b0; rst_n = 1'b0;
        in_valid = 1'b0; in_score = 27'sd0; in_x = 9'd0; in_y = 8'd0;
        repeat (5) @(negedge clk);
        rst_n = 1'b1;
        repeat (5) @(negedge clk);

        // Frames 0 and 1 back-to-back: frame 0's resolver overlaps frame 1.
        drive_frame(0);
        drive_frame(1);
        stop_input();
        wait_result(0, 20000);
        wait_result(1, 20000);

        check_count(0, 16'd7, 1'b0);
        check_comp(0, 0, cap_c0[0], 27'sd600, 9'd20, 9'd20, 8'd9, 8'd9, 18'd1);
        check_comp(0, 1, cap_c1[0], 27'sd500, 9'd2, 9'd4, 8'd2, 8'd4, 18'd9);
        check_comp(0, 2, cap_c2[0], 27'sd400, 9'd10, 9'd12, 8'd2, 8'd4, 18'd3);
        check_comp(0, 3, cap_c3[0], 27'sd300, 9'd2, 9'd7, 8'd6, 8'd7, 18'd10);
        // Top-8: G (peak 280), E (200), F (150) follow the original top-4.
        check_comp(0, 4, cap_c4[0], 27'sd280, 9'd14, 9'd20, 8'd2, 8'd3, 18'd11);
        check_comp(0, 5, cap_c5[0], 27'sd200, 9'd16, 9'd17, 8'd0, 8'd0, 18'd2);
        check_comp(0, 6, cap_c6[0], 27'sd150, 9'd0, 9'd1, 8'd11, 8'd11, 18'd2);
        if (cap_c7[0] !== 104'd0) begin
            errors = errors + 1;
            $display("QFAIL: frame 0 has 7 components, slot 7 must be empty");
        end

        check_count(1, 16'd1, 1'b0);
        check_comp(1, 0, cap_c0[1], 27'sd700, 9'd5, 9'd6, 8'd5, 8'd6, 18'd4);
        if ((cap_c1[1] !== 104'd0) || (cap_c2[1] !== 104'd0) ||
            (cap_c3[1] !== 104'd0) || (cap_c4[1] !== 104'd0) ||
            (cap_c5[1] !== 104'd0) || (cap_c6[1] !== 104'd0) ||
            (cap_c7[1] !== 104'd0)) begin
            errors = errors + 1;
            $display("QFAIL: frame 1 should only fill slot 0");
        end

        // Empty frame: no runs, but the frame event must still resolve.
        drive_frame(2);
        stop_input();
        wait_result(2, 20000);
        check_count(2, 16'd0, 1'b0);
        if ((cap_c0[2] !== 104'd0) || (cap_c1[2] !== 104'd0) ||
            (cap_c2[2] !== 104'd0) || (cap_c3[2] !== 104'd0) ||
            (cap_c4[2] !== 104'd0) || (cap_c5[2] !== 104'd0) ||
            (cap_c6[2] !== 104'd0) || (cap_c7[2] !== 104'd0)) begin
            errors = errors + 1;
            $display("QFAIL: empty frame should emit zero components");
        end

        // Label overflow: 20 isolated pixels, only 15 labels available.
        drive_frame(3);
        stop_input();
        wait_result(3, 20000);
        check_count(3, 16'd15, 1'b1);
        check_comp(3, 0, cap_c0[3], 27'sd400, 9'd0, 9'd0, 8'd0, 8'd0, 18'd1);

        if (errors == 0)
            $display("QPASS: CCL 8-connectivity, union-find, bbox/area/peak/centroid, top-8, overflow");
        else
            $display("QFAIL: CCL errors=%0d", errors);
        $finish;
    end
endmodule
