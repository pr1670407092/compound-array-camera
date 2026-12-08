`timescale 1ns/1ps
// Self-check for ds_roi_pack: latch two candidates, capture the next frame,
// verify header words, pixel data, clamping at the right/bottom edge, and
// per-ROI checksums.  Deployment geometry: 16x16 ROI, 8-channel interface.
module tb_roi_pack;
    localparam integer DW = 192;
    localparam integer DH = 96;
    localparam integer ROI_W = 16;
    localparam integer ROI_H = 16;
    localparam integer N_ROI = 8;
    localparam integer DEPTH = ROI_W * ROI_H;

    reg clk = 0;
    always #10 clk = ~clk;

    reg rst_n = 0;
    reg in_valid = 0;
    reg [15:0] in_data = 0;
    reg [8:0] in_x = 0;
    reg [7:0] in_y = 0;
    reg in_frame_end = 0;

    reg cand_valid = 0;
    reg [15:0] cand_count = 0;
    reg [8:0] cand_x0 = 0, cand_x1 = 0, cand_x2 = 0, cand_x3 = 0;
    reg [8:0] cand_x4 = 0, cand_x5 = 0, cand_x6 = 0, cand_x7 = 0;
    reg [7:0] cand_y0 = 0, cand_y1 = 0, cand_y2 = 0, cand_y3 = 0;
    reg [7:0] cand_y4 = 0, cand_y5 = 0, cand_y6 = 0, cand_y7 = 0;
    reg signed [26:0] cand_s0 = 0, cand_s1 = 0, cand_s2 = 0, cand_s3 = 0;
    reg signed [26:0] cand_s4 = 0, cand_s5 = 0, cand_s6 = 0, cand_s7 = 0;

    wire pack_valid, pack_sop, pack_eop, pack_done;
    wire [15:0] pack_data;
    wire [2:0] pack_idx;
    wire [15:0] meta_frame_id, meta_count;
    wire [8:0] meta_x0, meta_x1, meta_x2, meta_x3;
    wire [8:0] meta_x4, meta_x5, meta_x6, meta_x7;
    wire [7:0] meta_y0, meta_y1, meta_y2, meta_y3;
    wire [7:0] meta_y4, meta_y5, meta_y6, meta_y7;
    wire signed [26:0] meta_s0, meta_s1, meta_s2, meta_s3;
    wire signed [26:0] meta_s4, meta_s5, meta_s6, meta_s7;
    wire [31:0] chk0, chk1, chk2, chk3;
    wire [31:0] chk4, chk5, chk6, chk7;
    wire [3:0] packed_n;
    wire [31:0] pack_crc;

    ds_roi_pack #(
        .DW(DW), .DH(DH),
        .ROI_W(ROI_W), .ROI_H(ROI_H), .N_ROI(N_ROI)
    ) dut (
        .clk(clk), .rst_n(rst_n),
        .in_valid(in_valid), .in_data(in_data),
        .in_x(in_x), .in_y(in_y), .in_frame_end(in_frame_end),
        .cand_valid(cand_valid), .cand_count(cand_count),
        .cand_x0(cand_x0), .cand_x1(cand_x1),
        .cand_x2(cand_x2), .cand_x3(cand_x3),
        .cand_x4(cand_x4), .cand_x5(cand_x5),
        .cand_x6(cand_x6), .cand_x7(cand_x7),
        .cand_y0(cand_y0), .cand_y1(cand_y1),
        .cand_y2(cand_y2), .cand_y3(cand_y3),
        .cand_y4(cand_y4), .cand_y5(cand_y5),
        .cand_y6(cand_y6), .cand_y7(cand_y7),
        .cand_s0(cand_s0), .cand_s1(cand_s1),
        .cand_s2(cand_s2), .cand_s3(cand_s3),
        .cand_s4(cand_s4), .cand_s5(cand_s5),
        .cand_s6(cand_s6), .cand_s7(cand_s7),
        .pack_ready(1'b1),
        .pack_valid(pack_valid), .pack_data(pack_data),
        .pack_sop(pack_sop), .pack_eop(pack_eop),
        .pack_idx(pack_idx), .pack_done(pack_done),
        .meta_frame_id(meta_frame_id), .meta_count(meta_count),
        .meta_x0(meta_x0), .meta_x1(meta_x1),
        .meta_x2(meta_x2), .meta_x3(meta_x3),
        .meta_x4(meta_x4), .meta_x5(meta_x5),
        .meta_x6(meta_x6), .meta_x7(meta_x7),
        .meta_y0(meta_y0), .meta_y1(meta_y1),
        .meta_y2(meta_y2), .meta_y3(meta_y3),
        .meta_y4(meta_y4), .meta_y5(meta_y5),
        .meta_y6(meta_y6), .meta_y7(meta_y7),
        .meta_s0(meta_s0), .meta_s1(meta_s1),
        .meta_s2(meta_s2), .meta_s3(meta_s3),
        .meta_s4(meta_s4), .meta_s5(meta_s5),
        .meta_s6(meta_s6), .meta_s7(meta_s7),
        .chk0(chk0), .chk1(chk1), .chk2(chk2), .chk3(chk3),
        .chk4(chk4), .chk5(chk5), .chk6(chk6), .chk7(chk7),
        .packed_n(packed_n), .pack_crc(pack_crc)
    );

    integer errors = 0;
    integer x, y, k;
    integer roi;
    reg [15:0] base;
    reg [15:0] word;
    reg [15:0] hdr [0:7];
    reg [15:0] pix [0:DEPTH-1];
    reg [15:0] exp_pix;
    reg [31:0] exp_chk;
    reg [31:0] exp_crc;
    reg [8:0] exp_x0;
    reg [7:0] exp_y0;
    reg signed [26:0] exp_s;

    task drive_frame(input [15:0] b);
        integer xx, yy;
        begin
            for (yy = 0; yy < DH; yy = yy + 1) begin
                for (xx = 0; xx < DW; xx = xx + 1) begin
                    @(negedge clk);
                    in_valid = 1'b1;
                    in_data = b + xx + yy * DW;
                    in_x = xx[8:0];
                    in_y = yy[7:0];
                    in_frame_end = (xx == DW - 1) && (yy == DH - 1);
                end
            end
            @(negedge clk);
            in_valid = 1'b0;
            in_frame_end = 1'b0;
        end
    endtask

    task get_word(output [15:0] w, output sop, output eop, output [2:0] idx);
        begin
            @(negedge clk);
            while (!pack_valid) @(negedge clk);
            w = pack_data;
            sop = pack_sop;
            eop = pack_eop;
            idx = pack_idx;
        end
    endtask

    task read_roi(input integer r, output [15:0] h0, h1, h2, h3, h4, h5, h6, h7);
        integer kk;
        reg [15:0] w;
        reg s, e;
        reg [2:0] ii;
        begin
            // Wait for this ROI's SOP.
            get_word(w, s, e, ii);
            while (!(s && (ii == r[2:0]))) get_word(w, s, e, ii);
            if (!s) begin
                $display("FAIL: ROI %0d missing SOP", r);
                errors = errors + 1;
            end
            h0 = w;
            get_word(h1, s, e, ii); if (s || e) begin $display("FAIL: ROI %0d header1 sop/eop", r); errors = errors + 1; end
            get_word(h2, s, e, ii); if (s || e) begin $display("FAIL: ROI %0d header2 sop/eop", r); errors = errors + 1; end
            get_word(h3, s, e, ii); if (s || e) begin $display("FAIL: ROI %0d header3 sop/eop", r); errors = errors + 1; end
            get_word(h4, s, e, ii); if (s || e) begin $display("FAIL: ROI %0d header4 sop/eop", r); errors = errors + 1; end
            get_word(h5, s, e, ii); if (s || e) begin $display("FAIL: ROI %0d header5 sop/eop", r); errors = errors + 1; end
            get_word(h6, s, e, ii); if (s || e) begin $display("FAIL: ROI %0d header6 sop/eop", r); errors = errors + 1; end
            get_word(h7, s, e, ii); if (s || e) begin $display("FAIL: ROI %0d header7 sop/eop", r); errors = errors + 1; end
            for (kk = 0; kk < DEPTH; kk = kk + 1) begin
                get_word(pix[kk], s, e, ii);
                if (s) begin $display("FAIL: ROI %0d unexpected SOP at pixel %0d", r, kk); errors = errors + 1; end
                if ((kk == DEPTH - 1) && !e) begin
                    $display("FAIL: ROI %0d missing EOP", r);
                    errors = errors + 1;
                end
                if ((kk != DEPTH - 1) && e) begin
                    $display("FAIL: ROI %0d early EOP at pixel %0d", r, kk);
                    errors = errors + 1;
                end
            end
        end
    endtask

    initial begin
        repeat (5) @(negedge clk);
        rst_n = 1;
        repeat (2) @(negedge clk);

        // Frame 0 establishes the frame counter.
        drive_frame(16'd0);

        // Two candidates: one interior, one clamped at the right/bottom edge.
        @(negedge clk);
        cand_valid = 1'b1;
        cand_count = 16'd2;
        cand_x0 = 9'd2; cand_y0 = 8'd2; cand_s0 = 27'sd111;
        cand_x1 = 9'd190; cand_y1 = 8'd94; cand_s1 = 27'sd222;
        @(negedge clk);
        cand_valid = 1'b0;

        // Frame 1 is captured.
        drive_frame(16'd1000);

        // Read ROI 0.
        read_roi(0, hdr[0], hdr[1], hdr[2], hdr[3], hdr[4], hdr[5], hdr[6], hdr[7]);
        exp_x0 = 9'd0; exp_y0 = 8'd0; exp_s = 27'sd111;
        exp_chk = 0;
        for (k = 0; k < DEPTH; k = k + 1) begin
            exp_pix = 16'd1000 + (exp_x0 + (k % ROI_W)) + (exp_y0 + (k / ROI_W)) * DW;
            exp_chk = exp_chk + exp_pix;
            if (pix[k] !== exp_pix) begin
                $display("FAIL: ROI0 pixel %0d got %0d exp %0d", k, pix[k], exp_pix);
                errors = errors + 1;
            end
        end
        if (hdr[0] !== 16'hA55A) begin $display("FAIL: ROI0 sync %h", hdr[0]); errors = errors + 1; end
        if (hdr[1] !== {7'd0, exp_x0}) begin $display("FAIL: ROI0 x %0d", hdr[1]); errors = errors + 1; end
        if (hdr[2] !== {8'd0, exp_y0}) begin $display("FAIL: ROI0 y %0d", hdr[2]); errors = errors + 1; end
        if (hdr[3] !== exp_s[15:0]) begin $display("FAIL: ROI0 score lo %0d", hdr[3]); errors = errors + 1; end
        if (hdr[4] !== {5'd0, exp_s[26:16]}) begin $display("FAIL: ROI0 score hi %0d", hdr[4]); errors = errors + 1; end
        if (hdr[5] !== 16'd1) begin $display("FAIL: ROI0 frame %0d", hdr[5]); errors = errors + 1; end
        if (hdr[6] !== 16'd0) begin $display("FAIL: ROI0 idx %0d", hdr[6]); errors = errors + 1; end
        if (hdr[7] !== 16'h5AA5) begin $display("FAIL: ROI0 end %h", hdr[7]); errors = errors + 1; end
        if (chk0 !== exp_chk) begin $display("FAIL: ROI0 checksum %0d exp %0d", chk0, exp_chk); errors = errors + 1; end

        exp_crc = 32'd0;
        for (k = 0; k < 8; k = k + 1) exp_crc = exp_crc + hdr[k];
        for (k = 0; k < DEPTH; k = k + 1) exp_crc = exp_crc + pix[k];

        // Read ROI 1 (candidate at 190,94 -> origin clamped to 176,80).
        read_roi(1, hdr[0], hdr[1], hdr[2], hdr[3], hdr[4], hdr[5], hdr[6], hdr[7]);
        exp_x0 = 9'd176; exp_y0 = 8'd80; exp_s = 27'sd222;
        exp_chk = 0;
        for (k = 0; k < DEPTH; k = k + 1) begin
            exp_pix = 16'd1000 + (exp_x0 + (k % ROI_W)) + (exp_y0 + (k / ROI_W)) * DW;
            exp_chk = exp_chk + exp_pix;
            if (pix[k] !== exp_pix) begin
                $display("FAIL: ROI1 pixel %0d got %0d exp %0d", k, pix[k], exp_pix);
                errors = errors + 1;
            end
        end
        if (hdr[0] !== 16'hA55A) begin $display("FAIL: ROI1 sync %h", hdr[0]); errors = errors + 1; end
        if (hdr[1] !== {7'd0, exp_x0}) begin $display("FAIL: ROI1 x %0d", hdr[1]); errors = errors + 1; end
        if (hdr[2] !== {8'd0, exp_y0}) begin $display("FAIL: ROI1 y %0d", hdr[2]); errors = errors + 1; end
        if (hdr[3] !== exp_s[15:0]) begin $display("FAIL: ROI1 score lo %0d", hdr[3]); errors = errors + 1; end
        if (hdr[4] !== {5'd0, exp_s[26:16]}) begin $display("FAIL: ROI1 score hi %0d", hdr[4]); errors = errors + 1; end
        if (hdr[5] !== 16'd1) begin $display("FAIL: ROI1 frame %0d", hdr[5]); errors = errors + 1; end
        if (hdr[6] !== 16'd1) begin $display("FAIL: ROI1 idx %0d", hdr[6]); errors = errors + 1; end
        if (hdr[7] !== 16'h5AA5) begin $display("FAIL: ROI1 end %h", hdr[7]); errors = errors + 1; end
        if (chk1 !== exp_chk) begin $display("FAIL: ROI1 checksum %0d exp %0d", chk1, exp_chk); errors = errors + 1; end

        for (k = 0; k < 8; k = k + 1) exp_crc = exp_crc + hdr[k];
        for (k = 0; k < DEPTH; k = k + 1) exp_crc = exp_crc + pix[k];

        // Wait for the pack_done pulse and check the metadata mirrors.
        k = 0;
        while (!pack_done && (k < 100)) begin
            @(negedge clk);
            k = k + 1;
        end
        if (!pack_done) begin $display("FAIL: no pack_done"); errors = errors + 1; end
        if (packed_n !== 4'd2) begin $display("FAIL: packed_n %0d", packed_n); errors = errors + 1; end
        if (meta_count !== 16'd2) begin $display("FAIL: meta_count %0d", meta_count); errors = errors + 1; end
        if (meta_frame_id !== 16'd1) begin $display("FAIL: meta_frame_id %0d", meta_frame_id); errors = errors + 1; end
        if (meta_x0 !== 9'd0 || meta_y0 !== 8'd0) begin $display("FAIL: meta roi0 origin"); errors = errors + 1; end
        if (meta_x1 !== 9'd176 || meta_y1 !== 8'd80) begin $display("FAIL: meta roi1 origin"); errors = errors + 1; end
        if (chk2 !== 32'd0 || chk3 !== 32'd0 ||
            chk4 !== 32'd0 || chk5 !== 32'd0 ||
            chk6 !== 32'd0 || chk7 !== 32'd0) begin
            $display("FAIL: unused checksums nonzero");
            errors = errors + 1;
        end
        if (pack_crc !== exp_crc) begin $display("FAIL: pack_crc %0d exp %0d", pack_crc, exp_crc); errors = errors + 1; end

        if (errors == 0) $display("QPASS: ROI pack headers, pixels, clamping, checksums");
        else $display("QFAIL: %0d errors", errors);
        $finish;
    end

    initial begin
        #2000000;
        $display("TIMEOUT");
        $finish;
    end
endmodule
