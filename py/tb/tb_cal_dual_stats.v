`timescale 1ns/1ps
// Directed check for the dual-lane TAP1 statistics: run the CAL frame once
// and print the AE/AWB sums after the stats engines finish (before the gains
// update).  A Python checker compares them with the ideal "lane L + lane R
// after photometric pre-correction" full-canvas statistics.
module tb_cal_dual_stats;
    reg clk = 0;
    reg rst_n = 0;

    wire        out_valid;
    wire [15:0] out_data;
    wire [9:0]  out_x;
    wire [8:0]  out_y;
    wire        frame_end;
    wire [15:0] g_r_mon, g_b_mon, ae_gain_mon, fv_mon;

    unified_top #(
        .W(512), .H(256), .OVERLAP(64),
        .L_FILE("G:/python-G/phd/photo/py/data/stage1/chain/CAL/laneL.mem"),
        .R_FILE("G:/python-G/phd/photo/py/data/stage1/chain/CAL/laneR.mem"),
        .DL_FILE("G:/python-G/phd/photo/py/data/stage1/chain/CAL/deadL.mem"),
        .DR_FILE("G:/python-G/phd/photo/py/data/stage1/chain/CAL/deadR.mem"),
        .LB_FILE("G:/python-G/phd/photo/py/data/stage1/chain/CAL/nucbL.mem"),
        .LG_FILE("G:/python-G/phd/photo/py/data/stage1/chain/CAL/nucgL.mem"),
        .RB_FILE("G:/python-G/phd/photo/py/data/stage1/chain/CAL/nucbR.mem"),
        .RG_FILE("G:/python-G/phd/photo/py/data/stage1/chain/CAL/nucgR.mem"),
        .VL_FILE("G:/python-G/phd/photo/py/data/stage1/chain/CAL/vmapL.mem"),
        .VR_FILE("G:/python-G/phd/photo/py/data/stage1/chain/CAL/vmapR.mem"),
        .WGT_FILE("G:/python-G/phd/photo/py/data/stage1/chain/CAL/feather_w.mem"),
        .POW_FILE("G:/python-G/phd/photo/py/data/a3bench/rtl/math/pow6_lut.mem"),
        .LOG_FILE("G:/python-G/phd/photo/py/data/a3bench/rtl/math/log2_lut.mem"),
        .EXP_FILE("G:/python-G/phd/photo/py/data/a3bench/rtl/math/exp2_lut.mem"),
        .PG_L(4096), .PO_L(0), .PG_R(4452), .PO_R(-130)
    ) dut (
        .clk(clk), .rst_n(rst_n),
        .out_valid(out_valid), .out_data(out_data), .out_x(out_x), .out_y(out_y),
        .frame_end(frame_end), .g_r_mon(g_r_mon), .g_b_mon(g_b_mon),
        .ae_gain_mon(ae_gain_mon), .fv_mon(fv_mon)
    );

    integer printed = 0;
    integer cyc = 0;
    integer xseen = 0;
    reg [2:0] prev_state = 3'd7;
    always @(posedge clk) begin
        cyc <= cyc + 1;
        if (!xseen && dut.fifo_wr && ((^dut.fifo_wr_data) === 1'bx)) begin
            xseen = 1;
            $display("XW cyc=%0d lane=%b xw=%0d yw=%0d lv=%b ld=%b lx=%0d ly=%0d rv=%b rd=%b rx=%0d ry=%0d",
                     cyc, dut.samp_lane, dut.fifo_wr_x, dut.fifo_wr_y,
                     dut.l_nuc_valid, dut.l_nuc_data, dut.l_nuc_x, dut.l_nuc_y,
                     dut.r_nuc_valid, dut.r_nuc_data, dut.r_nuc_x, dut.r_nuc_y);
        end
        if (!xseen && dut.fifo_rd && ((^dut.fifo_data) === 1'bx)) begin
            xseen = 1;
            $display("XSTAT fifo cyc=%0d x=%0d y=%0d data=%b", cyc, dut.fifo_x, dut.fifo_y, dut.fifo_data);
        end
        if (!xseen && dut.l_nuc_valid && ((^dut.l_nuc_data) === 1'bx)) begin
            xseen = 1;
            $display("XSTAT L cyc=%0d x=%0d y=%0d data=%b", cyc, dut.l_nuc_x, dut.l_nuc_y, dut.l_nuc_data);
        end
        if (!xseen && dut.r_nuc_valid && ((^dut.r_nuc_data) === 1'bx)) begin
            xseen = 1;
            $display("XSTAT R cyc=%0d x=%0d y=%0d data=%b", cyc, dut.r_nuc_x, dut.r_nuc_y, dut.r_nuc_data);
        end
        if (dut.state != prev_state) begin
            $display("STATE %0d -> %0d cyc=%0d fe=%b empty=%b full=%b rdy=%b ardy=%b erdy=%b awbd=%b aed=%b ld=%b rd=%b gap=%0d cnt=%0d",
                     prev_state, dut.state, cyc, dut.fe, dut.fifo_empty, dut.fifo_full,
                     dut.fifo_ready, dut.awb_ready, dut.ae_ready, dut.awb_done,
                     dut.ae_hist_done, dut.l_done, dut.r_done, dut.gap,
                     dut.u_stats_fifo.count);
            prev_state <= dut.state;
        end
        if ((cyc % 200000) == 0)
            $display("TICK cyc=%0d st=%0d empty=%b full=%b rdy=%b ardy=%b erdy=%b cnt=%0d",
                     cyc, dut.state, dut.fifo_empty, dut.fifo_full, dut.fifo_ready,
                     dut.awb_ready, dut.ae_ready, dut.u_stats_fifo.count);
        if (dut.fe)
            $display("FE cyc=%0d ae_s=%0d ae_c=%0d awb_sum_r=%0d awb_cnt_r=%0d st=%0d sc=%0d fep=%b",
                     cyc, dut.u_ae_hist.s, dut.u_ae_hist.c, dut.sum_r, dut.cnt_r,
                     dut.u_ae_hist.st, dut.u_ae_hist.sc, dut.u_ae_hist.fe_pending);
        if (!printed && dut.awb_seen && dut.ae_seen) begin
            printed = 1;
            $display("DUAL_STATS ae_sum=%0d ae_count=%0d sum_r=%0d cnt_r=%0d sum_gr=%0d cnt_gr=%0d sum_gb=%0d cnt_gb=%0d sum_b=%0d cnt_b=%0d",
                     dut.ae_sum, dut.ae_count,
                     dut.sum_r, dut.cnt_r, dut.sum_gr, dut.cnt_gr,
                     dut.sum_gb, dut.cnt_gb, dut.sum_b, dut.cnt_b);
            $display("AEBG s=%0d c=%0d st=%0d sc=%0d fep=%b",
                     dut.u_ae_hist.s, dut.u_ae_hist.c, dut.u_ae_hist.st,
                     dut.u_ae_hist.sc, dut.u_ae_hist.fe_pending);
            $finish;
        end
    end

    initial begin
        clk = 0;
        forever #5 clk = ~clk;
    end

    initial begin
        rst_n = 0;
        #100;
        rst_n = 1;
        #20000000;
        $display("DUAL_STATS TIMEOUT");
        $finish;
    end
endmodule
