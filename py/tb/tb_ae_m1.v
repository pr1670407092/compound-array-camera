`timescale 1ns/1ps
// M1 wrapper check: same 20-frame level sequence as tb_ae, but through the
// start/done handshake used by unified/quad.  Expected gains come from
// golden.ae_export (post-update clamp).
module tb_ae_m1;
    reg clk = 0;
    reg rst_n = 0;
    reg start = 0;
    reg enable = 1;
    reg [39:0] sum = 0;
    reg [23:0] count = 24'd4096;

    wire [15:0] gain;
    wire done;

    ae_ctrl_m1 dut (
        .clk(clk), .rst_n(rst_n), .start(start), .enable(enable),
        .sum(sum), .count(count), .target(16'h7333),
        .gain_q12(gain), .done(done)
    );

    reg [15:0] egain [0:19];
    initial $readmemh("G:/python-G/phd/photo/py/data/stage1/ae/exp_simple.mem", egain);

    integer f = 0;
    integer errors = 0;
    integer waits;

    task run_frame;
        input [15:0] level;
        begin
            sum = {8'd0, level} * 32'd4096;
            @(posedge clk);
            start <= 1'b1;
            @(posedge clk);
            start <= 1'b0;
            waits = 0;
            while ((done !== 1'b1) && (waits < 64)) begin
                @(posedge clk);
                #1;
                waits = waits + 1;
            end
            if (done !== 1'b1) begin
                errors = errors + 1;
                $display("AE_M1 DONE TIMEOUT frame=%0d", f);
            end
            $display("AE_M1 %0d level=%0d got=%04x exp=%04x", f, level, gain, egain[f]);
            if (gain !== egain[f]) begin
                errors = errors + 1;
                $display("AE_M1 MISMATCH frame=%0d got=%04x exp=%04x", f, gain, egain[f]);
            end
            @(posedge clk);
            #1;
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
        for (f = 0; f < 10; f = f + 1) run_frame(16'hA000);
        for (f = 10; f < 20; f = f + 1) run_frame(16'h2000);
        if (errors == 0) $display("AE_M1_PASS frames=20 gain=%h", gain);
        else $display("AE_M1_FAIL errors=%0d gain=%h", errors, gain);
        $finish;
    end
endmodule
