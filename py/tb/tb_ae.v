`timescale 1ns/1ps
module tb_ae;
    reg clk = 0;
    reg rst_n = 0;
    reg valid = 0;
    reg [15:0] data = 0;
    reg frame_end = 0;

    wire [39:0] sum;
    wire [17:0] count;
    wire [17:0] clip_cnt;
    wire        done;
    wire [15:0] gain;

    ae_stats u_stats (
        .clk(clk), .rst_n(rst_n), .in_valid(valid), .in_data(data),
        .frame_end(frame_end), .sum(sum), .count(count), .clip_cnt(clip_cnt), .done(done)
    );

    ae_ctrl u_ctrl (
        .clk(clk), .rst_n(rst_n), .done(done), .sum(sum), .count(count),
        .target(16'h7333), .gain_q12(gain)
    );

    integer i, f;
    integer errors = 0;
    reg [15:0] egain [0:19];
    initial $readmemh("G:/python-G/phd/photo/py/data/stage1/ae/exp_simple.mem", egain);

    task run_frame;
        input [15:0] level;
        begin
            for (i = 0; i < 4096; i = i + 1) begin
                valid = 1;
                data = level;
                @(posedge clk);
            end
            valid = 0;
            frame_end = 1;
            @(posedge clk);
            frame_end = 0;
            repeat (8) @(posedge clk);
            $display("AE %0d level=%0d got=%04x exp=%04x", f, level, gain, egain[f]);
            if (gain !== egain[f]) begin
                errors = errors + 1;
                $display("AE MISMATCH frame=%0d got=%04x exp=%04x", f, gain, egain[f]);
            end
        end
    endtask

    initial begin
        clk = 0;
        forever #5 clk = ~clk;
    end

    initial begin
        rst_n = 0;
        repeat (5) @(posedge clk);
        rst_n = 1;
        $display("gain0=%h", gain);

        for (f = 0; f < 10; f = f + 1) run_frame(16'hA000);
        for (f = 10; f < 20; f = f + 1) run_frame(16'h2000);

        if (errors == 0)
            $display("AE_PASS frames=20 gain=%h", gain);
        else
            $display("AE_FAIL errors=%0d gain=%h", errors, gain);
        $finish;
    end
endmodule
