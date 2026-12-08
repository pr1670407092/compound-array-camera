`timescale 1ns/1ps
// Full-depth FIFO test: a 64x64 checkerboard is one 8-connected component and
// produces 2048 single-pixel runs.  The pixel rate is slowed so the merge
// engine keeps up and the 512-entry run FIFO stays shallow, forcing both the
// write and read addresses to wrap four times without overflow.
module tb_ccl_wrap;
    localparam integer W = 64;
    localparam integer H = 64;
    localparam integer MAX_RUNS = 64;
    localparam integer MAX_LABELS = 256;
    localparam integer FIFO_DEPTH = 512;
    localparam integer GAP = 32;

    reg clk, rst_n;
    reg in_valid;
    reg signed [26:0] in_score;
    reg [8:0] in_x;
    reg [7:0] in_y;

    wire out_valid;
    wire [15:0] out_count;
    wire [103:0] out_c0, out_c1, out_c2, out_c3;
    wire out_overflow;

    integer errors = 0;
    integer fx, fy, k;
    reg seen;
    reg [15:0] cap_count;
    reg [103:0] cap_c0;
    reg        cap_ov;

`ifdef NETLIST
    ds_ccl dut (
        .clk(clk), .rst_n(rst_n),
        .in_valid(in_valid), .in_score(in_score), .in_x(in_x), .in_y(in_y),
        .out_valid(out_valid), .out_count(out_count),
        .out_c0(out_c0), .out_c1(out_c1), .out_c2(out_c2), .out_c3(out_c3),
        .out_overflow(out_overflow)
    );
`else
    ds_ccl #(
        .W(W), .H(H), .MAX_RUNS(MAX_RUNS), .MAX_LABELS(MAX_LABELS),
        .FIFO_DEPTH(FIFO_DEPTH), .THRESH(27'sd100)
    ) dut (
        .clk(clk), .rst_n(rst_n),
        .in_valid(in_valid), .in_score(in_score), .in_x(in_x), .in_y(in_y),
        .out_valid(out_valid), .out_count(out_count),
        .out_c0(out_c0), .out_c1(out_c1), .out_c2(out_c2), .out_c3(out_c3),
        .out_overflow(out_overflow)
    );
`endif

    always #10 clk = ~clk;

    always @(posedge clk) begin
        if (out_valid && !seen) begin
            cap_count <= out_count;
            cap_c0 <= out_c0;
            cap_ov <= out_overflow;
            seen <= 1'b1;
        end
    end

    task drive_pixel(input integer x, input integer y, input integer on);
        begin
            @(negedge clk);
            in_valid = 1'b1;
            in_x = x[8:0];
            in_y = y[7:0];
            in_score = on ? 27'sd500 : 27'sd0;
            @(negedge clk);
            in_valid = 1'b0;
            in_score = 27'sd0;
            repeat (GAP - 2) @(negedge clk);
        end
    endtask

    initial begin
        clk = 1'b0; rst_n = 1'b0;
        in_valid = 1'b0; in_score = 27'sd0; in_x = 9'd0; in_y = 8'd0;
        seen = 1'b0;
        cap_count = 16'd0; cap_c0 = 104'd0; cap_ov = 1'b0;
        repeat (5) @(negedge clk);
        rst_n = 1'b1;
        repeat (5) @(negedge clk);

        for (fy = 0; fy < H; fy = fy + 1)
            for (fx = 0; fx < W; fx = fx + 1)
                drive_pixel(fx, fy, ((fx + fy) % 2) == 0);

        k = 0;
        while (!seen && (k < 400000)) begin
            @(posedge clk);
            k = k + 1;
        end
        if (!seen) begin
            errors = errors + 1;
            $display("QFAIL: no result after FIFO wrap test");
        end else begin
            if (cap_count !== 16'd1) begin
                errors = errors + 1;
                $display("QFAIL: count=%0d expected 1", cap_count);
            end
            if (cap_ov !== 1'b0) begin
                errors = errors + 1;
                $display("QFAIL: unexpected overflow");
            end
            if (cap_c0[26:0] !== 27'sd500) begin
                errors = errors + 1;
                $display("QFAIL: peak=%0d expected 500", cap_c0[26:0]);
            end
            if (cap_c0[35:27] !== 9'd0 || cap_c0[44:36] !== 9'd63 ||
                cap_c0[52:45] !== 8'd0 || cap_c0[60:53] !== 8'd63) begin
                errors = errors + 1;
                $display("QFAIL: bbox=(%0d,%0d)-(%0d,%0d) expected (0,0)-(63,63)",
                         cap_c0[35:27], cap_c0[52:45], cap_c0[44:36], cap_c0[60:53]);
            end
            if (cap_c0[78:61] !== 18'd2048) begin
                errors = errors + 1;
                $display("QFAIL: area=%0d expected 2048", cap_c0[78:61]);
            end
            if (cap_c0[91:79] !== 13'd504 || cap_c0[103:92] !== 12'd504) begin
                errors = errors + 1;
                $display("QFAIL: centroid=(%0d,%0d) expected (504,504) Q4",
                         cap_c0[91:79], cap_c0[103:92]);
            end
        end

        if (errors == 0)
            $display("QPASS: CCL 512-deep FIFO wrap, 64x64 checkerboard");
        else
            $display("QFAIL: CCL FIFO wrap errors=%0d", errors);
        $finish;
    end
endmodule
