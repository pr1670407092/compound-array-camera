`timescale 1ns/1ps
module tb_ae_v2;
    localparam FRAMES = "G:/python-G/phd/photo/py/data/a3bench/rtl/ae/frames.mem";
`ifdef AE_MODE2
    localparam EG = "G:/python-G/phd/photo/py/data/stage1/ae/exp_v2_mode2.mem";
    localparam [1:0] MODE = 2'd2;
`else
    localparam EG = "G:/python-G/phd/photo/py/data/stage1/ae/exp_v2_mode1.mem";
    localparam [1:0] MODE = 2'd1;
`endif
    localparam LOGF = "G:/python-G/phd/photo/py/data/a3bench/rtl/math/log2_lut.mem";
    localparam EXPF = "G:/python-G/phd/photo/py/data/a3bench/rtl/math/exp2_lut.mem";

    reg clk = 0, rst_n = 0;
    always #5 clk = ~clk;

    reg [39:0] fsum [0:59];
    reg [23:0] fcnt [0:59];
    reg [15:0] fp50 [0:59];
    reg [15:0] fp99 [0:59];
    reg [23:0] fclip [0:59];
    reg [15:0] egain [0:59];
    integer fd, i, rc;

    reg start = 0, enable = 1;
    reg [1:0] mode = 1;
    reg [39:0] sum = 0;
    reg [23:0] count = 0;
    reg [15:0] p50 = 0, p99 = 0;
    reg [23:0] clip_cnt = 0;
    wire [15:0] gain;
    wire done, converged;

    ae_ctrl_v2 #(.LOG_LUT(LOGF), .EXP_LUT(EXPF)) u_ctrl (
        .clk(clk), .rst_n(rst_n), .start(start), .enable(enable), .mode(mode),
        .target(16'h7333), .sum(sum), .count(count), .p50_q16(p50), .p99_q16(p99),
        .clip_cnt(clip_cnt), .gain_q12(gain), .done(done), .converged(converged)
    );

    initial begin
        fd = $fopen(FRAMES, "r");
        if (fd == 0) begin $display("AEV_NO_FILE"); $finish; end
        for (i = 0; i < 60; i = i + 1) begin
            rc = $fscanf(fd, "%h %h %h %h %h\n", fsum[i], fcnt[i], fp50[i], fp99[i], fclip[i]);
        end
        $fclose(fd);
        $readmemh(EG, egain);
    end

    integer k;
    integer errors = 0;
    reg [1:0] tstate = 0;
    always @(posedge clk) begin
        if (!rst_n) begin
            start <= 0; k <= 0; tstate <= 0; mode <= MODE; errors <= 0;
        end else begin
            start <= 0;
            if (k < 60) begin
                case (tstate)
                    2'd0: begin
                        if (!done) begin
                            sum <= fsum[k]; count <= fcnt[k]; p50 <= fp50[k]; p99 <= fp99[k]; clip_cnt <= fclip[k];
                            tstate <= 1;
                        end
                    end
                    2'd1: begin
                        start <= 1;
                        tstate <= 2;
                    end
                    2'd2: begin
                        if (done) begin
                            $display("AEV %0d got=%04x exp=%04x", k, gain, egain[k]);
                            if (gain !== egain[k]) begin
                                errors = errors + 1;
                                if (errors < 10)
                                    $display("AEV MISMATCH frame=%0d got=%04x exp=%04x", k, gain, egain[k]);
                            end
                            k <= k + 1;
                            tstate <= 0;
                        end
                    end
                endcase
            end else if (k == 60) begin
                if (errors == 0) $display("AEV_PASS mode=%0d frames=%0d", MODE, k);
                else $display("AEV_FAIL mode=%0d errors=%0d", MODE, errors);
                $finish;
            end
        end
    end

    initial begin
        rst_n = 0;
        repeat (10) @(posedge clk);
        rst_n = 1;
        #20_000_000;
        $display("AEV_TIMEOUT");
        $finish;
    end
endmodule
