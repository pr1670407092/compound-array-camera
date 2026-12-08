`timescale 1ns/1ps
module tb_quad;
    reg clk = 0;
    reg rst_n = 0;
    wire out_valid;
    wire [15:0] out_data;
    wire [9:0] out_x;
    wire [8:0] out_y;
    wire frame_end;
    wire [15:0] g_r, g_b, ae, fv;

    quad_top #(
        .W(512), .H(256), .OVERLAP(64), .VOVER(62),
        .L_FILE("G:/python-G/phd/photo/py/data/board/C05/laneL.mem"),
        .R_FILE("G:/python-G/phd/photo/py/data/board/C05/laneR.mem"),
        .BL_FILE("G:/python-G/phd/photo/py/data/board/C05/laneLb.mem"),
        .BR_FILE("G:/python-G/phd/photo/py/data/board/C05/laneRb.mem"),
        .DL_FILE("G:/python-G/phd/photo/py/data/board/C05/deadL.mem"),
        .DR_FILE("G:/python-G/phd/photo/py/data/board/C05/deadR.mem"),
        .LB_FILE("G:/python-G/phd/photo/py/data/board/C05/nucbL.mem"),
        .LG_FILE("G:/python-G/phd/photo/py/data/board/C05/nucgL.mem"),
        .RB_FILE("G:/python-G/phd/photo/py/data/board/C05/nucbR.mem"),
        .RG_FILE("G:/python-G/phd/photo/py/data/board/C05/nucgR.mem"),
        .VL_FILE("G:/python-G/phd/photo/py/data/board/C05/vmapL.mem"),
        .VR_FILE("G:/python-G/phd/photo/py/data/board/C05/vmapR.mem"),
        .WGT_FILE("G:/python-G/phd/photo/py/data/board/C05/feather_w.mem"),
        .POW_FILE("G:/python-G/phd/photo/py/data/a3bench/rtl/math/pow6_lut.mem"),
        .LOG_FILE("G:/python-G/phd/photo/py/data/a3bench/rtl/math/log2_lut.mem"),
        .EXP_FILE("G:/python-G/phd/photo/py/data/a3bench/rtl/math/exp2_lut.mem")
    ) dut (
        .clk(clk), .rst_n(rst_n),
        .out_valid(out_valid), .out_data(out_data), .out_x(out_x), .out_y(out_y),
        .frame_end(frame_end), .g_r_mon(g_r), .g_b_mon(g_b), .ae_gain_mon(ae), .fv_mon(fv)
    );

    integer fd;
    initial fd = $fopen("G:/python-G/phd/photo/py/sim/quad/quad_out.mem", "w");
    integer frames = 0, pixels = 0, expy = 0, yerr = 0, lenerr = 0;
    integer xerr = 0, rowx = 0, rowlen = 0, first = 1, fpix = 0, fbad = 0;
    always @(posedge clk) begin
        if (out_valid) begin
            pixels = pixels + 1; fpix = fpix + 1;
            if (frames == 0) $fwrite(fd, "%04x\n", out_data);
            if (out_x == 0) begin
                if (!first && rowlen != 960) lenerr = lenerr + 1;
                if (out_y != expy) yerr = yerr + 1;
                expy = out_y + 1;
                first = 0; rowlen = 0; rowx = 0;
            end
            if (out_x != rowx) xerr = xerr + 1;
            rowx = out_x + 1;
            rowlen = rowlen + 1;
        end
        if (frame_end) begin
            frames = frames + 1;
            if ((rowlen != 960) && (rowlen != 0)) lenerr = lenerr + 1;
            $display("QFRAME %0d pixels=%0d rows=%0d yerr=%0d xerr=%0d lenerr=%0d gR=%0d gB=%0d ae=%0d fv=%0d",
                     frames, pixels, expy, yerr, xerr, lenerr, g_r, g_b, ae, fv);
            if ((fpix != 430080) || (yerr != 0) || (xerr != 0) || (lenerr != 0)) begin
                fbad = fbad + 1;
                $display("QFAIL frame %0d fpix=%0d", frames, fpix);
            end else if (frames >= 2) begin
                if (fbad == 0) $display("QPASS 2 frames 960x448");
                else $display("QFAIL total=%0d", fbad);
            end
            fpix = 0; expy = 0; yerr = 0; xerr = 0; lenerr = 0;
            rowlen = 0; rowx = 0; first = 1;
            if (frames >= 1) $fclose(fd);
            if (frames >= 2) $finish;
        end
    end

    initial begin
        clk = 0;
        forever #10 clk = ~clk;
    end

    initial begin
        rst_n = 0;
        #200;
        rst_n = 1;
        $display("QDBG st=%0d tdone=%b%b bstart=%b topv=%b botv=%b fempty=%b awbd=%b aed=%b fe=%b", dut.state, dut.t0_done, dut.t1_done, dut.b_start, dut.top_valid, dut.bot_valid, dut.fifo_empty, dut.awb_done, dut.ae_done, frame_end);
        #2000000000;
        $display("QTIMEOUT frames=%0d pixels=%0d y=%0d", frames, pixels, out_y);
        $finish;
    end
endmodule
