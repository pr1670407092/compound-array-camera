`timescale 1ns/1ps
// Pixel-exact stitch test for the EDGE_REPLICATE=1 path used by quad/unified.
module tb_stitch_er_rtl;
    localparam integer W = 512;
    localparam integer OV = 64;
    localparam integer H = 8;
    localparam integer WOUT = 2 * W - OV;

    reg clk = 0;
    reg rst_n = 0;
    reg run = 0;
    reg l_valid = 0, r_valid = 0;
    reg [15:0] l_data = 0, r_data = 0;
    reg [9:0] l_x = 0, r_x = 0;
    reg [8:0] y = 0;
    wire out_valid;
    wire [15:0] out_data;
    wire [9:0] out_x;
    wire [8:0] out_y;
    wire row_done;

    stitch_rowbuf_pp #(
        .W(W), .OVERLAP(OV), .EDGE_REPLICATE(1),
        .WGT_FILE("G:/python-G/phd/photo/py/data/stage3/feather_w.mem")
    ) dut (
        .clk(clk), .rst_n(rst_n), .run(run), .y(y),
        .l_valid(l_valid), .l_data(l_data), .l_x(l_x),
        .r_valid(r_valid), .r_data(r_data), .r_x(r_x),
        .out_valid(out_valid), .out_data(out_data),
        .out_x(out_x), .out_y(out_y), .row_done(row_done)
    );

    reg [15:0] laneL [0:H*W-1];
    reg [15:0] laneR [0:H*W-1];
    reg [15:0] ref [0:H*WOUT-1];
    initial begin
        $readmemh("G:/python-G/phd/photo/py/data/stage3/st_laneL.mem", laneL);
        $readmemh("G:/python-G/phd/photo/py/data/stage3/st_laneR.mem", laneR);
        $readmemh("G:/python-G/phd/photo/py/data/stage3/ref_stitch_er.mem", ref);
    end

    integer checked = 0;
    integer errors = 0;
    integer extra = 0;
    reg tail = 0;

    always @(posedge clk) begin
        if (out_valid) begin
            if (!tail) begin
                if ((out_y * WOUT + out_x) !== checked) begin
                    errors = errors + 1;
                    if (errors < 8)
                        $display("STITCH_ER_ORDER got_idx=%0d exp_idx=%0d", out_y * WOUT + out_x, checked);
                end else if (out_data !== ref[out_y * WOUT + out_x]) begin
                    errors = errors + 1;
                    if (errors < 8)
                        $display("MISMATCH y=%0d x=%0d got=%0d exp=%0d",
                                 out_y, out_x, out_data, ref[out_y * WOUT + out_x]);
                end
                checked = checked + 1;
                if (checked == H * WOUT) tail = 1;
            end else begin
                extra = extra + 1;
                errors = errors + 1;
                if (extra < 8)
                    $display("STITCH_ER_TAIL idx=%0d", out_y * WOUT + out_x);
            end
        end
    end

    initial begin
        wait (tail);
        #5000;
        $display("STITCH_ER DONE checked=%0d errors=%0d", checked, errors);
        $finish;
    end

    integer xx, yy;
    initial begin
        clk = 0;
        forever #5 clk = ~clk;
    end

    initial begin
        rst_n = 0;
        #100;
        rst_n = 1;
        #100;
        run = 1;
        for (yy = 0; yy < H; yy = yy + 1) begin
            y = yy;
            // Real BPC-fed stream: win3x3 drops the last column, so l_x only
            // reaches W-2.
            for (xx = 0; xx < W - 1; xx = xx + 1) begin
                @(negedge clk);
                l_valid = 1; r_valid = 1;
                l_x = xx; r_x = xx;
                l_data = laneL[yy * W + xx];
                r_data = laneR[yy * W + xx];
                @(negedge clk);
                l_valid = 0; r_valid = 0;
                @(negedge clk);
                @(negedge clk);
            end
        end
        #2000000;
        $display("STITCH_ER TIMEOUT checked=%0d errors=%0d", checked, errors);
        $finish;
    end
endmodule
