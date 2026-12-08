`timescale 1ns/1ps
// Unit test for py/rtl/af_luma2x2.v only.
//
// Two DUT instances:
//   A: a 511x255 frame with in_eol at column 510 -> output 255x127.  The odd
//      last column and row must be discarded.
//   B: ten 128x128 frames with in_eol at column 127 -> output 64x64.  Ten
//      frames prove in_sof resets the row parity (no drift).
//
// Both streams include deliberate in_valid bubbles, as quad_top/unified_top
// present roughly one pixel every three clocks.  Every output pixel, out_sof
// and out_eol is compared against the arithmetic of
// golden.af_ref.af_luma2x2_rtl: q = (a+b+c+d+2)>>2.
module tb_af_pre;
    localparam integer AW = 255, AH = 127;   // A output geometry
    localparam integer BW = 64,  BH = 64;    // B output geometry

    reg clk = 0;
    reg rst_n = 0;

    reg        va = 0;
    reg [15:0] da = 0;
    reg        sofa = 0, eola = 0;
    wire       ova;
    wire [15:0] oda;
    wire       osa, oea;
    af_luma2x2 #(.W(512), .EOL_AT(510)) dut_a (
        .clk(clk), .rst_n(rst_n), .in_valid(va), .in_data(da),
        .in_sof(sofa), .in_eol(eola),
        .out_valid(ova), .out_data(oda), .out_sof(osa), .out_eol(oea)
    );

    reg        vb = 0;
    reg [15:0] db = 0;
    reg        sofb = 0, eolb = 0;
    wire       ovb;
    wire [15:0] odb;
    wire       osb, oeb;
    af_luma2x2 #(.W(128), .EOL_AT(127)) dut_b (
        .clk(clk), .rst_n(rst_n), .in_valid(vb), .in_data(db),
        .in_sof(sofb), .in_eol(eolb),
        .out_valid(ovb), .out_data(odb), .out_sof(osb), .out_eol(oeb)
    );

    always #5 clk = ~clk;

    // Deterministic stimulus; low-order variation makes rounding observable.
    function [15:0] pix(input integer r, input integer c);
        pix = 16'h1000 + ((r * 37 + c * 91) % 257);
    endfunction

    function [15:0] ref2x2(input integer r, input integer c);
        reg [17:0] s;
        begin
            s = {2'b0, pix(2*r, 2*c)} + {2'b0, pix(2*r, 2*c+1)}
              + {2'b0, pix(2*r+1, 2*c)} + {2'b0, pix(2*r+1, 2*c+1)} + 18'd2;
            ref2x2 = s[17:2];
        end
    endfunction

    // Checkers ---------------------------------------------------------------
    integer oc_a = 0, oc_b = 0;
    reg [31:0] sum_a = 0, sum_b = 0;
    reg [15:0] fst_a = 0, fst_b = 0;
    integer err_a = 0, err_b = 0;
    reg clr_a = 0, clr_b = 0;

    always @(posedge clk) begin
        if (!rst_n) begin
            oc_a <= 0; sum_a <= 0; fst_a <= 0;
        end else if (clr_a) begin
            oc_a <= 0; sum_a <= 0; fst_a <= 0;
        end else if (ova) begin
            if (oda !== ref2x2(oc_a / AW, oc_a % AW)) begin
                if (err_a < 8)
                    $display("AF_PRE A VALUE idx=%0d got=%0d exp=%0d",
                             oc_a, oda, ref2x2(oc_a / AW, oc_a % AW));
                err_a = err_a + 1;
            end
            if (osa !== (oc_a == 0)) begin
                if (err_a < 8) $display("AF_PRE A SOF idx=%0d got=%b", oc_a, osa);
                err_a = err_a + 1;
            end
            if (oea !== ((oc_a % AW) == AW - 1)) begin
                if (err_a < 8) $display("AF_PRE A EOL idx=%0d got=%b", oc_a, oea);
                err_a = err_a + 1;
            end
            if (oc_a == 0) fst_a <= oda;
            sum_a <= sum_a + oda;
            oc_a <= oc_a + 1;
        end
    end

    always @(posedge clk) begin
        if (!rst_n) begin
            oc_b <= 0; sum_b <= 0; fst_b <= 0;
        end else if (clr_b) begin
            oc_b <= 0; sum_b <= 0; fst_b <= 0;
        end else if (ovb) begin
            if (odb !== ref2x2(oc_b / BW, oc_b % BW)) begin
                if (err_b < 8)
                    $display("AF_PRE B VALUE idx=%0d got=%0d exp=%0d",
                             oc_b, odb, ref2x2(oc_b / BW, oc_b % BW));
                err_b = err_b + 1;
            end
            if (osb !== (oc_b == 0)) begin
                if (err_b < 8) $display("AF_PRE B SOF idx=%0d got=%b", oc_b, osb);
                err_b = err_b + 1;
            end
            if (oeb !== ((oc_b % BW) == BW - 1)) begin
                if (err_b < 8) $display("AF_PRE B EOL idx=%0d got=%b", oc_b, oeb);
                err_b = err_b + 1;
            end
            if (oc_b == 0) fst_b <= odb;
            sum_b <= sum_b + odb;
            oc_b <= oc_b + 1;
        end
    end

    // Stimulus ---------------------------------------------------------------
    task send_a_pixel(input integer rr, input integer cc, input integer gg);
        begin
            repeat (gg) @(posedge clk);
            va <= 1; da <= pix(rr, cc);
            sofa <= (rr == 0) && (cc == 0);
            eola <= (cc == 510);
            @(posedge clk);
            va <= 0; sofa <= 0; eola <= 0;
        end
    endtask

    task send_b_pixel(input integer rr, input integer cc, input integer gg);
        begin
            repeat (gg) @(posedge clk);
            vb <= 1; db <= pix(rr, cc);
            sofb <= (rr == 0) && (cc == 0);
            eolb <= (cc == 127);
            @(posedge clk);
            vb <= 0; sofb <= 0; eolb <= 0;
        end
    endtask

    integer rr, cc, gg, fr;
    integer derr_a = 0, derr_b = 0;
    reg [31:0] sum_b0 = 0;
    reg [15:0] fst_b0 = 0;

    initial begin
        wait (rst_n == 1'b1);
        repeat (2) @(posedge clk);
        // A: 511x255 odd-tail frame, run once.
        clr_a <= 1; @(posedge clk); clr_a <= 0;
        for (rr = 0; rr < 255; rr = rr + 1) begin
            for (cc = 0; cc < 511; cc = cc + 1) begin
                gg = (rr * 3 + cc * 5) % 3;
                send_a_pixel(rr, cc, gg);
            end
        end
        repeat (12) @(posedge clk);
        #1;
        if (oc_a !== AW * AH) begin
            derr_a = derr_a + 1;
            $display("AF_PRE A COUNT got=%0d exp=%0d", oc_a, AW * AH);
        end
        $display("AF_PRE A done count=%0d sum=%0d first=%0d", oc_a, sum_a, fst_a);

        // B: ten 128x128 frames; results must not drift.
        for (fr = 0; fr < 10; fr = fr + 1) begin
            clr_b <= 1; @(posedge clk); clr_b <= 0;
            for (rr = 0; rr < 128; rr = rr + 1) begin
                for (cc = 0; cc < 128; cc = cc + 1) begin
                    gg = (rr * 3 + cc * 5 + fr) % 3;
                    send_b_pixel(rr, cc, gg);
                end
            end
            repeat (12) @(posedge clk);
            #1;
            if (oc_b !== BW * BH) begin
                derr_b = derr_b + 1;
                $display("AF_PRE B COUNT frame=%0d got=%0d exp=%0d", fr, oc_b, BW * BH);
            end
            if (fr == 0) begin
                sum_b0 = sum_b; fst_b0 = fst_b;
            end else if ((sum_b !== sum_b0) || (fst_b !== fst_b0)) begin
                derr_b = derr_b + 1;
                $display("AF_PRE B DRIFT frame=%0d sum=%0d/%0d first=%0d/%0d",
                         fr, sum_b, sum_b0, fst_b, fst_b0);
            end
            $display("AF_PRE B frame=%0d count=%0d sum=%0d first=%0d",
                     fr, oc_b, sum_b, fst_b);
        end

        if ((err_a + derr_a + err_b + derr_b) == 0)
            $display("AF_PRE_PASS frames=10 a=%0dx%0d b=%0dx%0d",
                     AW, AH, BW, BH);
        else
            $display("AF_PRE_FAIL a_err=%0d b_err=%0d a_chk=%0d b_chk=%0d",
                     derr_a, derr_b, err_a, err_b);
        $finish;
    end

    initial begin
        rst_n = 0;
        repeat (10) @(posedge clk);
        rst_n = 1;
        #50_000_000;
        $display("AF_PRE_TIMEOUT");
        $finish;
    end
endmodule
