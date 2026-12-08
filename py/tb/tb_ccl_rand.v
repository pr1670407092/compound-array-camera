`timescale 1ns/1ps
// Differential CCL test: Python generates random 32x16 maps plus expected
// packed component records (rand_vectors.vh).  Every component has a unique
// peak, so the top-8 order is unambiguous.
module tb_ccl_rand;
    localparam integer W = 32;
    localparam integer H = 16;
    localparam integer MAX_RUNS = 64;
    localparam integer MAX_LABELS = 256;
    localparam integer FIFO_DEPTH = 512;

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

    reg [15:0] map [0:W*H-1];

    integer errors = 0;
    integer res_seen = 0;
    reg [15:0] cap_count [0:15];
    reg [103:0] cap_c0 [0:15];
    reg [103:0] cap_c1 [0:15];
    reg [103:0] cap_c2 [0:15];
    reg [103:0] cap_c3 [0:15];
    reg [103:0] cap_c4 [0:15];
    reg [103:0] cap_c5 [0:15];
    reg [103:0] cap_c6 [0:15];
    reg [103:0] cap_c7 [0:15];
    reg        cap_ov  [0:15];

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

    `include "G:/python-G/phd/photo/py/sim/ccl_rand/rand_vectors.vh"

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

    task automatic load_map(input integer fi);
        begin
            case (fi)
                0: $readmemh("G:/python-G/phd/photo/py/sim/ccl_rand/rand_map0.mem", map);
                1: $readmemh("G:/python-G/phd/photo/py/sim/ccl_rand/rand_map1.mem", map);
                2: $readmemh("G:/python-G/phd/photo/py/sim/ccl_rand/rand_map2.mem", map);
                3: $readmemh("G:/python-G/phd/photo/py/sim/ccl_rand/rand_map3.mem", map);
                4: $readmemh("G:/python-G/phd/photo/py/sim/ccl_rand/rand_map4.mem", map);
                5: $readmemh("G:/python-G/phd/photo/py/sim/ccl_rand/rand_map5.mem", map);
                6: $readmemh("G:/python-G/phd/photo/py/sim/ccl_rand/rand_map6.mem", map);
                default: $readmemh("G:/python-G/phd/photo/py/sim/ccl_rand/rand_map7.mem", map);
            endcase
        end
    endtask

    task automatic drive_frame(input integer fi);
        integer fx, fy;
        begin
            load_map(fi);
            for (fy = 0; fy < H; fy = fy + 1) begin
                for (fx = 0; fx < W; fx = fx + 1) begin
                    @(negedge clk);
                    in_valid = 1'b1;
                    in_score = $signed({11'd0, map[fy*W+fx]});
                    in_x = fx[8:0];
                    in_y = fy[7:0];
                end
            end
            @(negedge clk);
            in_valid = 1'b0;
            in_score = 27'sd0;
        end
    endtask

    task automatic wait_result(input integer idx);
        integer k;
        begin
            k = 0;
            while ((res_seen <= idx) && (k < 20000)) begin
                @(posedge clk);
                k = k + 1;
            end
            if (res_seen <= idx) begin
                errors = errors + 1;
                $display("QFAIL: timeout frame %0d (seen=%0d)", idx, res_seen);
            end
        end
    endtask

    task automatic check_frame(input integer fi);
        begin
            if (cap_count[fi] !== exp_count[fi]) begin
                errors = errors + 1;
                $display("QFAIL: frame %0d count=%0d expected %0d",
                         fi, cap_count[fi], exp_count[fi]);
            end
            if (cap_ov[fi] !== 1'b0) begin
                errors = errors + 1;
                $display("QFAIL: frame %0d unexpected overflow", fi);
            end
            if (cap_c0[fi] !== exp_c0[fi]) begin
                errors = errors + 1;
                $display("QFAIL: frame %0d c0=%h expected %h", fi, cap_c0[fi], exp_c0[fi]);
            end
            if (cap_c1[fi] !== exp_c1[fi]) begin
                errors = errors + 1;
                $display("QFAIL: frame %0d c1=%h expected %h", fi, cap_c1[fi], exp_c1[fi]);
            end
            if (cap_c2[fi] !== exp_c2[fi]) begin
                errors = errors + 1;
                $display("QFAIL: frame %0d c2=%h expected %h", fi, cap_c2[fi], exp_c2[fi]);
            end
            if (cap_c3[fi] !== exp_c3[fi]) begin
                errors = errors + 1;
                $display("QFAIL: frame %0d c3=%h expected %h", fi, cap_c3[fi], exp_c3[fi]);
            end
            if (cap_c4[fi] !== exp_c4[fi]) begin
                errors = errors + 1;
                $display("QFAIL: frame %0d c4=%h expected %h", fi, cap_c4[fi], exp_c4[fi]);
            end
            if (cap_c5[fi] !== exp_c5[fi]) begin
                errors = errors + 1;
                $display("QFAIL: frame %0d c5=%h expected %h", fi, cap_c5[fi], exp_c5[fi]);
            end
            if (cap_c6[fi] !== exp_c6[fi]) begin
                errors = errors + 1;
                $display("QFAIL: frame %0d c6=%h expected %h", fi, cap_c6[fi], exp_c6[fi]);
            end
            if (cap_c7[fi] !== exp_c7[fi]) begin
                errors = errors + 1;
                $display("QFAIL: frame %0d c7=%h expected %h", fi, cap_c7[fi], exp_c7[fi]);
            end
        end
    endtask

    integer fr;
    initial begin
        clk = 1'b0; rst_n = 1'b0;
        in_valid = 1'b0; in_score = 27'sd0; in_x = 9'd0; in_y = 8'd0;
        repeat (5) @(negedge clk);
        rst_n = 1'b1;
        repeat (5) @(negedge clk);

        for (fr = 0; fr < NRAND; fr = fr + 1) begin
            drive_frame(fr);
            wait_result(fr);
            check_frame(fr);
        end

        if (errors == 0)
            $display("QPASS: CCL random differential (8 frames, 32x16)");
        else
            $display("QFAIL: CCL random differential errors=%0d", errors);
        $finish;
    end
endmodule
