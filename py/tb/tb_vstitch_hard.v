`timescale 1ns/1ps
// S2-D: vertical hard seam. Top rows < VSTART pass through; the overlap
// takes top for bot_y < VOVER/2 and bottom otherwise, with no blending.
module tb_vstitch_hard;
    localparam integer W = 16;
    localparam integer HTOP = 32;
    localparam integer VOVER = 8;
    localparam integer VSTART = HTOP - VOVER;

    reg clk = 0;
    reg rst_n = 0;
    reg top_valid = 0, bot_valid = 0;
    reg [15:0] top_data = 0, bot_data = 0;
    reg [3:0] top_x = 0, bot_x = 0;
    reg [5:0] top_y = 0, bot_y = 0;

    wire out_valid;
    wire [15:0] out_data;
    wire [3:0] out_x;
    wire [5:0] out_y;
    wire frame_end;

    vertical_stitch_pp #(.W(W), .HTOP(HTOP), .VOVER(VOVER)) dut (
        .clk(clk), .rst_n(rst_n),
        .top_valid(top_valid), .top_data(top_data), .top_x(top_x), .top_y(top_y),
        .bot_valid(bot_valid), .bot_data(bot_data), .bot_x(bot_x), .bot_y(bot_y),
        .out_valid(out_valid), .out_data(out_data), .out_x(out_x), .out_y(out_y),
        .frame_end(frame_end)
    );

    reg [15:0] ref [0:HTOP*W-1];
    integer i, y, x;
    initial begin
        for (y = 0; y < HTOP; y = y + 1)
            for (x = 0; x < W; x = x + 1)
                if (y < VSTART + VOVER / 2)
                    ref[y*W+x] = 16'h1000 + y*W + x;
                else
                    ref[y*W+x] = 16'h2000 + (y-VSTART)*W + x;
    end

    integer checked = 0, errors = 0;

    always #5 clk = ~clk;

    always @(posedge clk) begin
        if (out_valid) begin
            if ((out_y * W + out_x) !== checked) begin
                errors = errors + 1;
                if (errors < 8)
                    $display("VS_ORDER got_idx=%0d exp_idx=%0d", out_y * W + out_x, checked);
            end else if (out_data !== ref[out_y * W + out_x]) begin
                errors = errors + 1;
                if (errors < 8)
                    $display("VS_MISMATCH y=%0d x=%0d got=%04x exp=%04x",
                             out_y, out_x, out_data, ref[out_y * W + out_x]);
            end
            checked = checked + 1;
        end
    end

    initial begin
        if ($test$plusargs("vcd")) begin
            $dumpfile("tb_vstitch_hard.vcd");
            $dumpvars(0, tb_vstitch_hard);
        end
        repeat (3) @(posedge clk);
        rst_n <= 1;
        @(posedge clk);

        // Top pair: 32 rows x 16 columns.
        for (y = 0; y < HTOP; y = y + 1) begin
            for (x = 0; x < W; x = x + 1) begin
                top_valid <= 1;
                top_data <= 16'h1000 + y*W + x;
                top_x <= x[9:0];
                top_y <= y[8:0];
                @(posedge clk);
            end
        end
        top_valid <= 0;
        @(posedge clk);

        // Bottom pair: 8 rows x 16 columns.
        for (y = 0; y < VOVER; y = y + 1) begin
            for (x = 0; x < W; x = x + 1) begin
                bot_valid <= 1;
                bot_data <= 16'h2000 + y*W + x;
                bot_x <= x[9:0];
                bot_y <= y[8:0];
                @(posedge clk);
            end
        end
        bot_valid <= 0;
        repeat (6) @(posedge clk);

        if (checked !== HTOP*W) begin
            errors = errors + 1;
            $display("VS_COUNT checked=%0d exp=%0d", checked, HTOP*W);
        end
        if (errors == 0)
            $display("VSTITCH_PASS rows=%0d checked=%0d errors=0", HTOP, checked);
        else
            $display("VSTITCH_FAIL checked=%0d errors=%0d", checked, errors);
        $finish;
    end
endmodule
