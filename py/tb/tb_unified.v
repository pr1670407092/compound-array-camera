`timescale 1ns/1ps
module tb_unified;
    reg clk = 0;
    reg rst_n = 0;
    wire out_valid;
    wire [15:0] out_data;
    wire [9:0] out_x;
    wire [8:0] out_y;
    wire frame_end;
    wire [15:0] g_r_mon, g_b_mon, ae_gain_mon, fv_mon;

    unified_top #(
        .W(512), .H(256), .OVERLAP(64),
        .L_FILE("G:/python-G/phd/photo/py/data/board/C05/laneL.mem"),
        .R_FILE("G:/python-G/phd/photo/py/data/board/C05/laneR.mem"),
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
        .frame_end(frame_end), .g_r_mon(g_r_mon), .g_b_mon(g_b_mon),
        .ae_gain_mon(ae_gain_mon), .fv_mon(fv_mon)
    );

    integer frames = 0;
    integer pixels = 0;
    always @(posedge clk) begin
        if (out_valid) pixels = pixels + 1;
        if (frame_end) begin
            frames = frames + 1;
            $display("FRAME %0d pixels=%0d gR=%0d gB=%0d ae=%0d fv=%0d", frames, pixels, g_r_mon, g_b_mon, ae_gain_mon, fv_mon);
            if (frames >= 3) $finish;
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
        #2000000;
        $display("DBG st=%0d stats=%b awb=%b ae=%b srcv=%b lnuc=%b lph=%b ldone=%b", dut.state, dut.stats_ready, dut.awb_ready, dut.ae_ready, dut.l_src_valid, dut.l_nuc_valid, dut.l_ph_valid, dut.l_done);
        $display("DBG2 awb_st=%0d ae_st=%0d awb_ready=%b ae_ready=%b lgate=%b", dut.u_awb_stats.st, dut.u_ae_hist.st, dut.awb_ready, dut.ae_ready, dut.l_gate_valid);
        $display("AEIV=%b AEIR=%b AEST=%0d AESC=%0d AEFE=%b AECLR=%b", dut.u_ae_hist.in_valid, dut.u_ae_hist.in_ready, dut.u_ae_hist.st, dut.u_ae_hist.sc, dut.u_ae_hist.fe_pending, dut.u_ae_hist.clr_done);
        $display("SRC nx=%0d ny=%0d raddr=%0d bv=%b ready=%b done=%b", dut.u_lsrc.nx, dut.u_lsrc.ny, dut.u_lsrc.raddr, dut.u_lsrc.buf_valid, dut.fifo_ready, dut.l_done);
        $display("ST rc=%0d lx=%0d ly=%0d lv=%b wb=%0d rd=%0d full=%b", dut.u_stitch.row_count, dut.l_ph_x, dut.l_ph_y, dut.l_ph_valid, dut.u_stitch.wr_bank, dut.u_stitch.rd_bank, dut.u_stitch.ready);
        #500000000;
        $display("TIMEOUT frames=%0d pixels=%0d gR=%0d gB=%0d ae=%0d", frames, pixels, g_r_mon, g_b_mon, ae_gain_mon);
        $finish;
    end
endmodule
