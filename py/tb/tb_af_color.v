`timescale 1ns/1ps
// S1-D: RTL AF pipeline on a colour Bayer focus stack (128x128, sharp at
// level 4).  A 2x2 luma prefilter turns the mosaic into 64x64 luma and af_fv
// sees 63x63.  Sums must match golden.af_ref.af_fv_bayer_rtl bit-exactly;
// the normalised FV curve peak must be level 4, the same as the Python
// luma/bayer curves.
module tb_af_color;
    localparam integer W = 128;
    localparam integer H = 128;
    localparam integer N = W * H;
    localparam D = "G:/python-G/phd/photo/py/data/stage1/af_color/";

    reg clk = 0;
    reg rst_n = 0;
    reg in_valid = 0;
    reg [15:0] in_data = 0;
    reg in_sof = 0, in_eol = 0, frame_end = 0;

    wire pre_valid;
    wire [15:0] pre_data;
    wire pre_sof, pre_eol;
    af_luma2x2 #(.W(W), .EOL_AT(W - 1)) u_pre (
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
        .roi_x0(10'd0), .roi_y0(9'd0), .roi_w(10'd63), .roi_h(9'd63),
        .frame_end(frame_end), .sum_fv(sum_fv), .sum_y(sum_y), .sum_lap(sum_lap),
        .count(count), .done(done), .win_valid(win_valid),
        .win_x(win_x), .win_y(win_y)
    );

    always #5 clk = ~clk;

    reg [55:0] esum [0:8];
    reg [39:0] esumy [0:8];
    reg signed [39:0] esuml [0:8];
    reg [23:0] ecnt [0:8];
    integer ei, erc, efd, errors = 0;
    initial begin
        efd = $fopen({D, "exp_af_color.mem"}, "r");
        if (efd == 0) begin $display("AF_COLOR_NO_EXPECTED"); $finish; end
        for (ei = 0; ei < 9; ei = ei + 1)
            erc = $fscanf(efd, "%h %h %h %h\n", esum[ei], esumy[ei], esuml[ei], ecnt[ei]);
        $fclose(efd);
    end

    reg [15:0] img [0:9*N-1];
    initial begin
        $readmemh({D, "level0.mem"}, img, 0*N, 1*N-1);
        $readmemh({D, "level1.mem"}, img, 1*N, 2*N-1);
        $readmemh({D, "level2.mem"}, img, 2*N, 3*N-1);
        $readmemh({D, "level3.mem"}, img, 3*N, 4*N-1);
        $readmemh({D, "level4.mem"}, img, 4*N, 5*N-1);
        $readmemh({D, "level5.mem"}, img, 5*N, 6*N-1);
        $readmemh({D, "level6.mem"}, img, 6*N, 7*N-1);
        $readmemh({D, "level7.mem"}, img, 7*N, 8*N-1);
        $readmemh({D, "level8.mem"}, img, 8*N, 9*N-1);
    end

    real fv_norm [0:8];
    real best;
    integer best_i, k, r, c;
    task run_level(input integer idx);
        begin
            for (r = 0; r < H; r = r + 1) begin
                for (c = 0; c < W; c = c + 1) begin
                    in_valid <= 1;
                    in_data <= img[idx * N + r * W + c];
                    in_sof <= (r == 0) && (c == 0);
                    in_eol <= (c == W - 1);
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
            $display("AF_COLOR_LEVEL %0d sum=%0d sumy=%0d cnt=%0d", idx, sum_fv, sum_y, count);
            if ((sum_fv !== esum[idx]) || (sum_y !== esumy[idx]) ||
                (sum_lap !== esuml[idx]) || (count !== ecnt[idx])) begin
                errors = errors + 1;
                $display("AF_COLOR MISMATCH level=%0d got=%0d/%0d/%0d/%0d exp=%0d/%0d/%0d/%0d",
                         idx, sum_fv, sum_y, sum_lap, count,
                         esum[idx], esumy[idx], esuml[idx], ecnt[idx]);
            end
            fv_norm[idx] = ($itor(sum_fv) * $itor(count)) /
                           ($itor(sum_y) * $itor(sum_y));
        end
    endtask

    initial begin
        rst_n = 0;
        repeat (10) @(posedge clk);
        rst_n = 1;
        repeat (2) @(posedge clk);
        for (k = 0; k < 9; k = k + 1) run_level(k);
        best = -1.0;
        best_i = 0;
        for (k = 0; k < 9; k = k + 1) begin
            if (fv_norm[k] > best) begin
                best = fv_norm[k];
                best_i = k;
            end
        end
        $display("AF_COLOR_PEAK %0d", best_i);
        if (best_i != 4) begin
            errors = errors + 1;
            $display("AF_COLOR PEAK level=%0d expected 4", best_i);
        end
        if (errors == 0)
            $display("AF_COLOR_PASS levels=9 peak=%0d", best_i);
        else
            $display("AF_COLOR_FAIL errors=%0d", errors);
        $finish;
    end
endmodule
