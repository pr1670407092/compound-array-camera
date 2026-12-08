`timescale 1ns/1ps
module tb_gain_rtl;
    localparam integer W = 128;
    localparam integer H = 128;
    localparam integer N = W * H;
    localparam STIM = "G:/python-G/phd/photo/py/data/stage1/gain/stim.mem";
    localparam EA   = "G:/python-G/phd/photo/py/data/stage1/gain/exp_awb.mem";
    localparam EE   = "G:/python-G/phd/photo/py/data/stage1/gain/exp_exposure.mem";

    reg clk = 0, rst_n = 0;
    always #5 clk = ~clk;

    reg [15:0] stim [0:N-1];
    reg [15:0] ea [0:4*N-1];
    reg [15:0] ee [0:4*N-1];
    initial begin
        $readmemh(STIM, stim);
        $readmemh(EA, ea);
        $readmemh(EE, ee);
    end

    reg in_valid = 0;
    reg [15:0] in_data = 0;
    reg [9:0] in_x = 0;
    reg [8:0] in_y = 0;
    reg in_sof = 0, in_eol = 0;
    reg awb_en = 1;
    reg [15:0] exp_gain = 16'd4096;

    wire awb_v;
    wire [15:0] awb_d;
    wire [9:0] awb_x;
    wire [8:0] awb_y;
    wire exp_v;
    wire [15:0] exp_d;
    wire exp_sof, exp_eol;

    awb_gain u_awb (
        .clk(clk), .rst_n(rst_n), .enable(awb_en), .in_valid(in_valid),
        .in_data(in_data), .in_x(in_x), .in_y(in_y),
        .gain_r_q12(16'd4452), .gain_b_q12(16'd5270),
        .out_valid(awb_v), .out_data(awb_d), .out_x(awb_x), .out_y(awb_y)
    );

    sim_exposure u_exp (
        .clk(clk), .rst_n(rst_n), .in_valid(in_valid), .in_data(in_data),
        .in_sof(in_sof), .in_eol(in_eol), .gain_q12(exp_gain),
        .out_valid(exp_v), .out_data(exp_d), .out_sof(exp_sof), .out_eol(exp_eol)
    );

    integer ga = 0, ge = 0, errors = 0;
    integer f, i;

    always @(posedge clk) begin
        if (rst_n && exp_v) begin
            if (exp_d !== ee[ge]) begin
                errors = errors + 1;
                if (errors < 12)
                    $display("GAIN MISMATCH exp idx=%0d got=%04x exp=%04x", ge, exp_d, ee[ge]);
            end
            ge = ge + 1;
        end
        if (rst_n && awb_v) begin
            if (awb_d !== ea[ga]) begin
                errors = errors + 1;
                if (errors < 12)
                    $display("GAIN MISMATCH awb idx=%0d got=%04x exp=%04x", ga, awb_d, ea[ga]);
            end
            if ((awb_x !== ((ga % N) % W)) || (awb_y !== ((ga % N) / W))) begin
                errors = errors + 1;
                if (errors < 12)
                    $display("GAIN MISMATCH awb xy idx=%0d got=%0d,%0d exp=%0d,%0d",
                             ga, awb_x, awb_y, (ga % N) % W, (ga % N) / W);
            end
            ga = ga + 1;
        end
    end

    initial begin
        rst_n = 0;
        repeat (10) @(posedge clk);
        rst_n = 1;
        @(negedge clk);
        for (f = 0; f < 4; f = f + 1) begin
            awb_en = (f < 2);
            case (f)
                0: exp_gain = 16'd4096;
                1: exp_gain = 16'd4452;
                2: exp_gain = 16'd65535;
                default: exp_gain = 16'd0;
            endcase
            for (i = 0; i < N; i = i + 1) begin
                in_valid = 1;
                in_data = stim[i];
                in_x = i % W;
                in_y = i / W;
                in_sof = (i == 0);
                in_eol = ((i % W) == (W - 1));
                @(negedge clk);
            end
            in_valid = 0;
            in_sof = 0;
            in_eol = 0;
            repeat (8) @(negedge clk);
        end
        repeat (8) @(negedge clk);
        if ((ga != 4 * N) || (ge != 4 * N)) begin
            errors = errors + 1;
            $display("GAIN COUNT ga=%0d ge=%0d exp=%0d", ga, ge, 4 * N);
        end
        if (errors == 0)
            $display("GAIN DONE checked=%0d errors=0", ge);
        else
            $display("GAIN FAIL checked=%0d errors=%0d", ge, errors);
        $finish;
    end
endmodule
