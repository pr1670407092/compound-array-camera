`timescale 1ns/1ps
// Full downstream-chain alignment: drive the same frames as the Python model
// and compare every downsample / background / matched-filter pixel, every CCL
// frame result, and the complete ROI-pack readout stream.
//
// The RTL suppresses ds_bg_iir out_valid for frames < FIRST_SCORE_FRAME (=9),
// so the matched filter/CCL only produce output for frames 9..11 and the ROI
// pack emits two readouts (captured from frames 10 and 11).  Vector geometry:
// ROI 16x16, top-8, 4224 pack words.
module tb_ds_chain_rtl;
    localparam integer W = 192;
    localparam integer H = 96;
    localparam integer F = 12;
    localparam integer N = W * H;
    localparam integer DW = W / 2;
    localparam integer DH = H / 2;
    localparam integer DN = DW * DH;
    localparam integer FIRST = 9;             // FIRST_SCORE_FRAME
    localparam integer NEMIT = F - FIRST;     // emitted score/CCL frames
    localparam integer NPACK = NEMIT - 1;     // packs (frame f >= FIRST+1)
    localparam integer NWORD = 4224;          // NPACK * N_ROI * (8 + 16*16)

    localparam STIM = "G:/python-G/phd/photo/py/data/stage2/stim.mem";
    localparam EDOWN = "G:/python-G/phd/photo/py/data/stage2/exp_down.mem";
    localparam EBG = "G:/python-G/phd/photo/py/data/stage2/exp_bg.mem";
    localparam EMF = "G:/python-G/phd/photo/py/data/stage2/exp_mf.mem";
    localparam ECC = "G:/python-G/phd/photo/py/data/stage2/exp_ccl_count.mem";
    localparam EOV = "G:/python-G/phd/photo/py/data/stage2/exp_ccl_ov.mem";
    localparam EPW = "G:/python-G/phd/photo/py/data/stage2/exp_pack_words.mem";
    localparam EPN = "G:/python-G/phd/photo/py/data/stage2/exp_pack_n.mem";
    localparam EPC = "G:/python-G/phd/photo/py/data/stage2/exp_pack_count.mem";
    localparam EPR = "G:/python-G/phd/photo/py/data/stage2/exp_pack_crc.mem";

    reg clk = 0;
    always #5 clk = ~clk;

    reg rst_n = 0;
    reg in_valid = 0;
    reg [15:0] in_data = 0;
    reg [9:0] in_x = 0;
    reg [8:0] in_y = 0;
    reg frame_end = 0;

    wire roi_frame_valid;
    wire [15:0] roi_count;
    wire [8:0] roi0_x, roi1_x, roi2_x, roi3_x;
    wire [8:0] roi4_x, roi5_x, roi6_x, roi7_x;
    wire [7:0] roi0_y, roi1_y, roi2_y, roi3_y;
    wire [7:0] roi4_y, roi5_y, roi6_y, roi7_y;
    wire signed [26:0] roi0_score, roi1_score, roi2_score, roi3_score;
    wire signed [26:0] roi4_score, roi5_score, roi6_score, roi7_score;
    wire [8:0] roi_w0, roi_w1, roi_w2, roi_w3;
    wire [8:0] roi_w4, roi_w5, roi_w6, roi_w7;
    wire [7:0] roi_h0, roi_h1, roi_h2, roi_h3;
    wire [7:0] roi_h4, roi_h5, roi_h6, roi_h7;
    wire [17:0] roi_area0, roi_area1, roi_area2, roi_area3;
    wire [17:0] roi_area4, roi_area5, roi_area6, roi_area7;
    wire roi_overflow;
    wire roi_pack_done;
    wire [31:0] roi_pack_crc;
    wire [15:0] roi_pack_frame_id, roi_pack_count;
    wire [8:0] roi_pack_x0, roi_pack_x1, roi_pack_x2, roi_pack_x3;
    wire [8:0] roi_pack_x4, roi_pack_x5, roi_pack_x6, roi_pack_x7;
    wire [7:0] roi_pack_y0, roi_pack_y1, roi_pack_y2, roi_pack_y3;
    wire [7:0] roi_pack_y4, roi_pack_y5, roi_pack_y6, roi_pack_y7;
    wire signed [26:0] roi_pack_s0, roi_pack_s1, roi_pack_s2, roi_pack_s3;
    wire signed [26:0] roi_pack_s4, roi_pack_s5, roi_pack_s6, roi_pack_s7;
    wire [31:0] roi_pack_chk0, roi_pack_chk1, roi_pack_chk2, roi_pack_chk3;
    wire [31:0] roi_pack_chk4, roi_pack_chk5, roi_pack_chk6, roi_pack_chk7;
    wire [3:0] roi_pack_n;

    downstream_top #(
        .W(W), .H(H), .ALPHA_NUM(13), .ALPHA_SHIFT(8), .WARMUP_FRAMES(8),
        .FIRST_SCORE_FRAME(FIRST), .ROI_W(16), .ROI_H(16), .N_ROI(8),
        .THRESH(27'sd200)
    ) dut (
        .clk(clk), .rst_n(rst_n),
        .in_valid(in_valid), .in_data(in_data), .in_x(in_x), .in_y(in_y),
        .frame_end(frame_end),
        .roi_frame_valid(roi_frame_valid), .roi_count(roi_count),
        .roi0_x(roi0_x), .roi0_y(roi0_y), .roi0_score(roi0_score),
        .roi1_x(roi1_x), .roi1_y(roi1_y), .roi1_score(roi1_score),
        .roi2_x(roi2_x), .roi2_y(roi2_y), .roi2_score(roi2_score),
        .roi3_x(roi3_x), .roi3_y(roi3_y), .roi3_score(roi3_score),
        .roi4_x(roi4_x), .roi4_y(roi4_y), .roi4_score(roi4_score),
        .roi5_x(roi5_x), .roi5_y(roi5_y), .roi5_score(roi5_score),
        .roi6_x(roi6_x), .roi6_y(roi6_y), .roi6_score(roi6_score),
        .roi7_x(roi7_x), .roi7_y(roi7_y), .roi7_score(roi7_score),
        .roi_w0(roi_w0), .roi_w1(roi_w1), .roi_w2(roi_w2), .roi_w3(roi_w3),
        .roi_w4(roi_w4), .roi_w5(roi_w5), .roi_w6(roi_w6), .roi_w7(roi_w7),
        .roi_h0(roi_h0), .roi_h1(roi_h1), .roi_h2(roi_h2), .roi_h3(roi_h3),
        .roi_h4(roi_h4), .roi_h5(roi_h5), .roi_h6(roi_h6), .roi_h7(roi_h7),
        .roi_area0(roi_area0), .roi_area1(roi_area1),
        .roi_area2(roi_area2), .roi_area3(roi_area3),
        .roi_area4(roi_area4), .roi_area5(roi_area5),
        .roi_area6(roi_area6), .roi_area7(roi_area7),
        .roi_overflow(roi_overflow),
        .roi_pack_done(roi_pack_done), .roi_pack_crc(roi_pack_crc),
        .roi_pack_frame_id(roi_pack_frame_id), .roi_pack_count(roi_pack_count),
        .roi_pack_x0(roi_pack_x0), .roi_pack_x1(roi_pack_x1),
        .roi_pack_x2(roi_pack_x2), .roi_pack_x3(roi_pack_x3),
        .roi_pack_x4(roi_pack_x4), .roi_pack_x5(roi_pack_x5),
        .roi_pack_x6(roi_pack_x6), .roi_pack_x7(roi_pack_x7),
        .roi_pack_y0(roi_pack_y0), .roi_pack_y1(roi_pack_y1),
        .roi_pack_y2(roi_pack_y2), .roi_pack_y3(roi_pack_y3),
        .roi_pack_y4(roi_pack_y4), .roi_pack_y5(roi_pack_y5),
        .roi_pack_y6(roi_pack_y6), .roi_pack_y7(roi_pack_y7),
        .roi_pack_s0(roi_pack_s0), .roi_pack_s1(roi_pack_s1),
        .roi_pack_s2(roi_pack_s2), .roi_pack_s3(roi_pack_s3),
        .roi_pack_s4(roi_pack_s4), .roi_pack_s5(roi_pack_s5),
        .roi_pack_s6(roi_pack_s6), .roi_pack_s7(roi_pack_s7),
        .roi_pack_chk0(roi_pack_chk0), .roi_pack_chk1(roi_pack_chk1),
        .roi_pack_chk2(roi_pack_chk2), .roi_pack_chk3(roi_pack_chk3),
        .roi_pack_chk4(roi_pack_chk4), .roi_pack_chk5(roi_pack_chk5),
        .roi_pack_chk6(roi_pack_chk6), .roi_pack_chk7(roi_pack_chk7),
        .roi_pack_n(roi_pack_n)
    );

    reg [15:0] stim [0:F*N-1];
    reg [15:0] ed [0:F*DN-1];
    reg [17:0] eb [0:NEMIT*DN-1];
    reg [26:0] em [0:NEMIT*DN-1];
    reg [15:0] ec [0:NEMIT-1];
    reg [103:0] ec0 [0:NEMIT-1], ec1 [0:NEMIT-1], ec2 [0:NEMIT-1], ec3 [0:NEMIT-1];
    reg [103:0] ec4 [0:NEMIT-1], ec5 [0:NEMIT-1], ec6 [0:NEMIT-1], ec7 [0:NEMIT-1];
    reg [0:0] eov [0:NEMIT-1];
    reg [8:0] erx0 [0:NEMIT-1], erx1 [0:NEMIT-1], erx2 [0:NEMIT-1], erx3 [0:NEMIT-1];
    reg [8:0] erx4 [0:NEMIT-1], erx5 [0:NEMIT-1], erx6 [0:NEMIT-1], erx7 [0:NEMIT-1];
    reg [7:0] ery0 [0:NEMIT-1], ery1 [0:NEMIT-1], ery2 [0:NEMIT-1], ery3 [0:NEMIT-1];
    reg [7:0] ery4 [0:NEMIT-1], ery5 [0:NEMIT-1], ery6 [0:NEMIT-1], ery7 [0:NEMIT-1];
    reg [15:0] epw [0:NWORD-1];
    reg [3:0] epn [0:NPACK-1];
    reg [15:0] epc [0:NPACK-1];
    reg [31:0] epr [0:NPACK-1];
    reg [31:0] echk0 [0:NPACK-1], echk1 [0:NPACK-1];
    reg [31:0] echk2 [0:NPACK-1], echk3 [0:NPACK-1];
    reg [31:0] echk4 [0:NPACK-1], echk5 [0:NPACK-1];
    reg [31:0] echk6 [0:NPACK-1], echk7 [0:NPACK-1];

    initial begin
        $readmemh(STIM, stim);
        $readmemh(EDOWN, ed);
        $readmemh(EBG, eb);
        $readmemh(EMF, em);
        $readmemh(ECC, ec);
        $readmemh(EOV, eov);
        $readmemh(EPW, epw);
        $readmemh(EPN, epn);
        $readmemh(EPC, epc);
        $readmemh(EPR, epr);
        $readmemh("G:/python-G/phd/photo/py/data/stage2/exp_ccl_c0.mem", ec0);
        $readmemh("G:/python-G/phd/photo/py/data/stage2/exp_ccl_c1.mem", ec1);
        $readmemh("G:/python-G/phd/photo/py/data/stage2/exp_ccl_c2.mem", ec2);
        $readmemh("G:/python-G/phd/photo/py/data/stage2/exp_ccl_c3.mem", ec3);
        $readmemh("G:/python-G/phd/photo/py/data/stage2/exp_ccl_c4.mem", ec4);
        $readmemh("G:/python-G/phd/photo/py/data/stage2/exp_ccl_c5.mem", ec5);
        $readmemh("G:/python-G/phd/photo/py/data/stage2/exp_ccl_c6.mem", ec6);
        $readmemh("G:/python-G/phd/photo/py/data/stage2/exp_ccl_c7.mem", ec7);
        $readmemh("G:/python-G/phd/photo/py/data/stage2/exp_roi_x0.mem", erx0);
        $readmemh("G:/python-G/phd/photo/py/data/stage2/exp_roi_x1.mem", erx1);
        $readmemh("G:/python-G/phd/photo/py/data/stage2/exp_roi_x2.mem", erx2);
        $readmemh("G:/python-G/phd/photo/py/data/stage2/exp_roi_x3.mem", erx3);
        $readmemh("G:/python-G/phd/photo/py/data/stage2/exp_roi_x4.mem", erx4);
        $readmemh("G:/python-G/phd/photo/py/data/stage2/exp_roi_x5.mem", erx5);
        $readmemh("G:/python-G/phd/photo/py/data/stage2/exp_roi_x6.mem", erx6);
        $readmemh("G:/python-G/phd/photo/py/data/stage2/exp_roi_x7.mem", erx7);
        $readmemh("G:/python-G/phd/photo/py/data/stage2/exp_roi_y0.mem", ery0);
        $readmemh("G:/python-G/phd/photo/py/data/stage2/exp_roi_y1.mem", ery1);
        $readmemh("G:/python-G/phd/photo/py/data/stage2/exp_roi_y2.mem", ery2);
        $readmemh("G:/python-G/phd/photo/py/data/stage2/exp_roi_y3.mem", ery3);
        $readmemh("G:/python-G/phd/photo/py/data/stage2/exp_roi_y4.mem", ery4);
        $readmemh("G:/python-G/phd/photo/py/data/stage2/exp_roi_y5.mem", ery5);
        $readmemh("G:/python-G/phd/photo/py/data/stage2/exp_roi_y6.mem", ery6);
        $readmemh("G:/python-G/phd/photo/py/data/stage2/exp_roi_y7.mem", ery7);
        $readmemh("G:/python-G/phd/photo/py/data/stage2/exp_pack_chk0.mem", echk0);
        $readmemh("G:/python-G/phd/photo/py/data/stage2/exp_pack_chk1.mem", echk1);
        $readmemh("G:/python-G/phd/photo/py/data/stage2/exp_pack_chk2.mem", echk2);
        $readmemh("G:/python-G/phd/photo/py/data/stage2/exp_pack_chk3.mem", echk3);
        $readmemh("G:/python-G/phd/photo/py/data/stage2/exp_pack_chk4.mem", echk4);
        $readmemh("G:/python-G/phd/photo/py/data/stage2/exp_pack_chk5.mem", echk5);
        $readmemh("G:/python-G/phd/photo/py/data/stage2/exp_pack_chk6.mem", echk6);
        $readmemh("G:/python-G/phd/photo/py/data/stage2/exp_pack_chk7.mem", echk7);
    end

    integer di = 0, bi = 0, mi = 0;       // per-tap pixel indices
    integer ci = 0, pi = 0, wi = 0;       // CCL frame, pack, pack-word indices
    integer checks = 0, errors = 0;
    reg ccl_got = 0, pack_got = 0;

    always @(posedge clk) begin
        if (rst_n) begin
            if (dut.u_ds.out_valid) begin
                if (dut.u_ds.out_data !== ed[di] ||
                    dut.u_ds.out_x !== ((di % DN) % DW) ||
                    dut.u_ds.out_y !== ((di % DN) / DW)) begin
                    errors = errors + 1;
                    if (errors < 12)
                        $display("DS MISMATCH down idx=%0d got d=%04x x=%0d y=%0d exp d=%04x x=%0d y=%0d",
                                 di, dut.u_ds.out_data, dut.u_ds.out_x, dut.u_ds.out_y,
                                 ed[di], (di % DN) % DW, (di % DN) / DW);
                end
                checks = checks + 1;
                di = di + 1;
            end
            if (dut.u_bg.out_valid) begin
                if (dut.u_bg.out_score !== eb[bi]) begin
                    errors = errors + 1;
                    if (errors < 12)
                        $display("DS MISMATCH bg idx=%0d got=%05x exp=%05x",
                                 bi, dut.u_bg.out_score, eb[bi]);
                end
                checks = checks + 1;
                bi = bi + 1;
            end
            if (dut.u_mf.out_valid) begin
                if (dut.u_mf.out_score !== em[mi]) begin
                    errors = errors + 1;
                    if (errors < 12)
                        $display("DS MISMATCH mf idx=%0d got=%07x exp=%07x",
                                 mi, dut.u_mf.out_score, em[mi]);
                end
                checks = checks + 1;
                mi = mi + 1;
            end
            if (roi_frame_valid) begin
                ccl_got <= 1'b1;
                if (roi_count !== ec[ci] ||
                    dut.u_ccl.out_c0 !== ec0[ci] ||
                    dut.u_ccl.out_c1 !== ec1[ci] ||
                    dut.u_ccl.out_c2 !== ec2[ci] ||
                    dut.u_ccl.out_c3 !== ec3[ci] ||
                    dut.u_ccl.out_c4 !== ec4[ci] ||
                    dut.u_ccl.out_c5 !== ec5[ci] ||
                    dut.u_ccl.out_c6 !== ec6[ci] ||
                    dut.u_ccl.out_c7 !== ec7[ci] ||
                    roi_overflow !== eov[ci] ||
                    roi0_x !== erx0[ci] || roi1_x !== erx1[ci] ||
                    roi2_x !== erx2[ci] || roi3_x !== erx3[ci] ||
                    roi4_x !== erx4[ci] || roi5_x !== erx5[ci] ||
                    roi6_x !== erx6[ci] || roi7_x !== erx7[ci] ||
                    roi0_y !== ery0[ci] || roi1_y !== ery1[ci] ||
                    roi2_y !== ery2[ci] || roi3_y !== ery3[ci] ||
                    roi4_y !== ery4[ci] || roi5_y !== ery5[ci] ||
                    roi6_y !== ery6[ci] || roi7_y !== ery7[ci]) begin
                    errors = errors + 1;
                    if (errors < 12)
                        $display("DS MISMATCH ccl frame=%0d got count=%0d ov=%0d c0=%026x exp count=%0d ov=%0d c0=%026x",
                                 ci, roi_count, roi_overflow, dut.u_ccl.out_c0,
                                 ec[ci], eov[ci], ec0[ci]);
                end
                checks = checks + 1;
                ci = ci + 1;
            end
            if (dut.u_pack.pack_valid) begin
                if (dut.u_pack.pack_data !== epw[wi]) begin
                    errors = errors + 1;
                    if (errors < 12)
                        $display("DS MISMATCH pack word idx=%0d got=%04x exp=%04x",
                                 wi, dut.u_pack.pack_data, epw[wi]);
                end
                checks = checks + 1;
                wi = wi + 1;
            end
            if (roi_pack_done) begin
                pack_got <= 1'b1;
                if (roi_pack_n !== epn[pi] ||
                    roi_pack_count !== epc[pi] ||
                    roi_pack_chk0 !== echk0[pi] ||
                    roi_pack_chk1 !== echk1[pi] ||
                    roi_pack_chk2 !== echk2[pi] ||
                    roi_pack_chk3 !== echk3[pi] ||
                    roi_pack_chk4 !== echk4[pi] ||
                    roi_pack_chk5 !== echk5[pi] ||
                    roi_pack_chk6 !== echk6[pi] ||
                    roi_pack_chk7 !== echk7[pi] ||
                    roi_pack_crc !== epr[pi]) begin
                    errors = errors + 1;
                    if (errors < 12)
                        $display("DS MISMATCH pack done idx=%0d got n=%0d count=%0d chk0=%08x crc=%08x exp n=%0d count=%0d chk0=%08x crc=%08x",
                                 pi, roi_pack_n, roi_pack_count, roi_pack_chk0,
                                 roi_pack_crc, epn[pi], epc[pi], echk0[pi], epr[pi]);
                end
                checks = checks + 1;
                pi = pi + 1;
            end
        end
    end

    integer f, i, k;
    task drive_frame(input integer fi);
        begin
            for (i = 0; i < N; i = i + 1) begin
                in_valid = 1;
                in_data = stim[fi*N+i];
                in_x = i % W;
                in_y = i / W;
                frame_end = (i == N-1);
                @(negedge clk);
            end
            in_valid = 0;
            frame_end = 0;
        end
    endtask

    task wait_flag(input integer which);   // 0 = ccl, 1 = pack
        begin
            k = 0;
            while ((which ? pack_got : ccl_got) == 0 && k < 200000) begin
                @(posedge clk);
                k = k + 1;
            end
            if (k >= 200000) begin
                errors = errors + 1;
                $display("DS TIMEOUT waiting for %s", which ? "pack_done" : "ccl_valid");
            end
        end
    endtask

    initial begin
        rst_n = 0;
        repeat (10) @(posedge clk);
        rst_n = 1;
        @(negedge clk);
        for (f = 0; f < F; f = f + 1) begin
            ccl_got = 0;
            pack_got = 0;
            drive_frame(f);
            // Frames < FIRST produce no downstream data: do not wait.
            if (f >= FIRST)
                wait_flag(0);
            if (f >= FIRST + 1)
                wait_flag(1);
        end
        repeat (10) @(posedge clk);
        if (di != F*DN || bi != NEMIT*DN || mi != NEMIT*DN) begin
            errors = errors + 1;
            $display("DS COUNT down=%0d bg=%0d mf=%0d exp=%0d/%0d",
                     di, bi, mi, F*DN, NEMIT*DN);
        end
        if (ci != NEMIT) begin
            errors = errors + 1;
            $display("DS COUNT ccl=%0d exp=%0d", ci, NEMIT);
        end
        if (pi != NPACK || wi != NWORD) begin
            errors = errors + 1;
            $display("DS COUNT pack=%0d words=%0d exp=%0d/%0d", pi, wi, NPACK, NWORD);
        end
        if (errors == 0)
            $display("DS DONE checks=%0d errors=0", checks);
        else
            $display("DS FAIL checks=%0d errors=%0d", checks, errors);
        $finish;
    end
endmodule
