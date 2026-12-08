`timescale 1ns/1ps
module tb_af;
    localparam integer W = 128;
    localparam integer H = 128;
    localparam integer N = W * H;
    localparam D = "G:/python-G/phd/photo/py/data/a3bench/rtl/af/";
    localparam LOGF = "G:/python-G/phd/photo/py/data/a3bench/rtl/math/log2_lut.mem";
    localparam ELEVELS = "G:/python-G/phd/photo/py/data/stage1/af/exp_af_levels.mem";
`ifdef AF_MODE0
    localparam SEARCH_MODE = 1'b0;
    localparam ESEARCH = "G:/python-G/phd/photo/py/data/stage1/af/exp_af_mode0.mem";
`else
    localparam SEARCH_MODE = 1'b1;
    localparam ESEARCH = "G:/python-G/phd/photo/py/data/stage1/af/exp_af_mode1.mem";
`endif

    reg [55:0] esum [0:8];
    reg [39:0] esumy [0:8];
    reg signed [39:0] esuml [0:8];
    reg [23:0] ecnt [0:8];
    reg signed [19:0] efv [0:8];
    reg [3:0] ebest;
    reg [3:0] esteps;
    reg efail;
    integer ei, efd, erc, errors = 0;
    initial begin
        efd = $fopen(ELEVELS, "r");
        if (efd == 0) begin $display("AF_NO_EXPECTED"); $finish; end
        for (ei = 0; ei < 9; ei = ei + 1)
            erc = $fscanf(efd, "%h %h %h %h %h\n", esum[ei], esumy[ei], esuml[ei], ecnt[ei], efv[ei]);
        $fclose(efd);
        efd = $fopen(ESEARCH, "r");
        if (efd == 0) begin $display("AF_NO_SEARCH_EXPECTED"); $finish; end
        erc = $fscanf(efd, "%d %d %d\n", ebest, esteps, efail);
        $fclose(efd);
    end

    reg clk = 0, rst_n = 0;
    always #5 clk = ~clk;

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

    reg in_valid = 0;
    reg [15:0] in_data = 0;
    reg in_sof = 0, in_eol = 0, frame_end = 0;
    wire win_valid;
    wire [9:0] win_x;
    wire [8:0] win_y;

    wire [55:0] sum_fv;
    wire [39:0] sum_y;
    wire signed [39:0] sum_lap;
    wire [23:0] count;
    wire fv_done;

    af_fv #(.W(W), .H(H)) u_fv (
        .clk(clk), .rst_n(rst_n), .in_valid(in_valid), .in_data(in_data),
        .in_sof(in_sof), .in_eol(in_eol), .metric(2'd0),
        .roi_x0(10'd1), .roi_y0(9'd1), .roi_w(10'd126), .roi_h(9'd126),
        .frame_end(frame_end), .sum_fv(sum_fv), .sum_y(sum_y), .sum_lap(sum_lap),
        .count(count), .done(fv_done), .win_valid(win_valid), .win_x(win_x), .win_y(win_y)
    );

    reg norm_valid = 0, fv_valid = 0;
    wire signed [19:0] fv_log;
    af_norm #(.LOG_LUT(LOGF)) u_norm (
        .sum_fv(sum_fv), .sum_y(sum_y), .count(count), .valid(norm_valid), .fv_log(fv_log)
    );

    reg search_start = 0, search_mode = SEARCH_MODE;
    wire [3:0] pos, best_pos, steps;
    wire [2:0] sstate;
    wire sdone, sfail;

    task check_result;
        begin
            $display("AF_BEST %0d steps=%0d fail=%0d", best_pos, steps, sfail);
            if ((best_pos !== ebest) || (steps !== esteps) || (sfail !== efail)) begin
                errors = errors + 1;
                $display("AF MISMATCH result got=%0d/%0d/%0d exp=%0d/%0d/%0d",
                         best_pos, steps, sfail, ebest, esteps, efail);
            end
            if (errors == 0)
                $display("AF_PASS mode=%0d", SEARCH_MODE);
            else
                $display("AF_FAIL mode=%0d errors=%0d", SEARCH_MODE, errors);
            $finish;
        end
    endtask

    af_search u_search (
        .clk(clk), .rst_n(rst_n), .start(search_start), .mode(search_mode),
        .fv_valid(fv_valid), .fv_log(fv_log), .pos(pos), .best_pos(best_pos),
        .state(sstate), .steps(steps), .done(sdone), .fail(sfail)
    );

    integer x = 0, y = 0, level = 0, idx = 0, wcnt = 0;
    reg [3:0] tstate = 0;

    always @(posedge clk) begin
        if (!rst_n) begin
            tstate <= 0; search_start <= 0; in_valid <= 0; frame_end <= 0;
            norm_valid <= 0; fv_valid <= 0; x <= 0; y <= 0; idx <= 0; wcnt <= 0;
        end else begin
            frame_end <= 0;
            norm_valid <= 0;
            fv_valid <= 0;
            case (tstate)
                4'd0: begin
                    search_start <= 1;
                    tstate <= 1;
                end
                4'd1: begin
                    search_start <= 0;
                    if (sdone) begin
                        check_result;
                    end else if (sstate == 3'd1) begin
                        level <= pos;
                        x <= 0; y <= 0; idx <= 0;
                        in_valid <= 1;
                        in_data <= img[pos * N];
                        in_sof <= 1;
                        in_eol <= 0;
                        tstate <= 2;
                    end
                end
                4'd2: begin
                    if (x == W - 1) begin
                        x <= 0;
                        if (y == H - 1) begin
                            in_valid <= 0; in_sof <= 0; in_eol <= 0;
                            tstate <= 3; wcnt <= 0;
                        end else begin
                            y <= y + 1;
                            in_data <= img[level * N + (y + 1) * W];
                            in_sof <= 0;
                            in_eol <= (W == 1);
                            idx <= idx + 1;
                        end
                    end else begin
                        x <= x + 1;
                        in_data <= img[level * N + y * W + x + 1];
                        in_sof <= 0;
                        in_eol <= (x + 1 == W - 1);
                        idx <= idx + 1;
                    end
                end
                4'd3: begin
                    wcnt <= wcnt + 1;
                    if (wcnt == 6) begin
                        frame_end <= 1;
                        tstate <= 4;
                    end
                end
                4'd4: begin
                    if (fv_done) begin
                        norm_valid <= 1;
                        fv_valid <= 1;
                        $display("AF_LEVEL %0d fv=%0d sum=%0d sumy=%0d cnt=%0d", level, fv_log, sum_fv, sum_y, count);
                        if ((fv_log !== efv[level]) || (sum_fv !== esum[level]) ||
                            (sum_y !== esumy[level]) || (sum_lap !== esuml[level]) ||
                            (count !== ecnt[level])) begin
                            errors = errors + 1;
                            $display("AF MISMATCH level=%0d fv=%0d/%0d sum=%0d/%0d sumy=%0d/%0d lap=%0d/%0d cnt=%0d/%0d",
                                     level, fv_log, efv[level], sum_fv, esum[level], sum_y, esumy[level],
                                     sum_lap, esuml[level], count, ecnt[level]);
                        end
                        tstate <= 5;
                    end
                end
                4'd5: begin
                    if (sdone) begin
                        check_result;
                    end else begin
                        tstate <= 6;
                    end
                end
                4'd6: begin
                    if (sdone) begin
                        check_result;
                    end else begin
                        tstate <= 1;
                    end
                end
            endcase
        end
    end

    initial begin
        rst_n = 0;
        repeat (10) @(posedge clk);
        rst_n = 1;
        #5_000_000;
        $display("AF_TIMEOUT");
        $finish;
    end
endmodule
