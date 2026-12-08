`timescale 1ns/1ps
// Board top: 4-lane 2x2 stitch (960x448) followed by stages 3-4
// (IIR background, Gaussian matched filter, 8-connected CCL) with an ROI
// UART packet.
module board_downstream_top (
    input  wire       sys_clk,
    input  wire       sys_rst_n,
    input  wire       key0,
    output wire [3:0] led,
    output wire       uart_txd
);
    wire out_valid;
    wire [15:0] out_data;
    wire [9:0]  out_x;
    wire [8:0]  out_y;
    wire frame_end;
    wire [15:0] g_r_mon, g_b_mon, ae_gain_mon, fv_mon;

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
    ) u_quad (
        .clk(sys_clk), .rst_n(sys_rst_n),
        .out_valid(out_valid), .out_data(out_data), .out_x(out_x), .out_y(out_y),
        .frame_end(frame_end), .g_r_mon(g_r_mon), .g_b_mon(g_b_mon),
        .ae_gain_mon(ae_gain_mon), .fv_mon(fv_mon)
    );

    wire               roi_frame_valid;
    wire [15:0]        roi_count;
    wire [8:0]         roi0_x, roi1_x, roi2_x, roi3_x;
    wire [8:0]         roi4_x, roi5_x, roi6_x, roi7_x;
    wire [7:0]         roi0_y, roi1_y, roi2_y, roi3_y;
    wire [7:0]         roi4_y, roi5_y, roi6_y, roi7_y;
    wire signed [26:0] roi0_score, roi1_score, roi2_score, roi3_score;
    wire signed [26:0] roi4_score, roi5_score, roi6_score, roi7_score;
    wire               roi_pack_done;
    wire [31:0]        roi_pack_crc;
    wire [15:0]        roi_pack_frame_id, roi_pack_count;
    wire [8:0]         roi_pack_x0, roi_pack_x1, roi_pack_x2, roi_pack_x3;
    wire [8:0]         roi_pack_x4, roi_pack_x5, roi_pack_x6, roi_pack_x7;
    wire [7:0]         roi_pack_y0, roi_pack_y1, roi_pack_y2, roi_pack_y3;
    wire [7:0]         roi_pack_y4, roi_pack_y5, roi_pack_y6, roi_pack_y7;
    wire signed [26:0] roi_pack_s0, roi_pack_s1, roi_pack_s2, roi_pack_s3;
    wire signed [26:0] roi_pack_s4, roi_pack_s5, roi_pack_s6, roi_pack_s7;
    wire [31:0]        roi_pack_chk0, roi_pack_chk1, roi_pack_chk2, roi_pack_chk3;
    wire [31:0]        roi_pack_chk4, roi_pack_chk5, roi_pack_chk6, roi_pack_chk7;
    wire [3:0]         roi_pack_n;
    wire [8:0]         roi_w0, roi_w1, roi_w2, roi_w3;
    wire [8:0]         roi_w4, roi_w5, roi_w6, roi_w7;
    wire [7:0]         roi_h0, roi_h1, roi_h2, roi_h3;
    wire [7:0]         roi_h4, roi_h5, roi_h6, roi_h7;
    wire [17:0]        roi_area0, roi_area1, roi_area2, roi_area3;
    wire [17:0]        roi_area4, roi_area5, roi_area6, roi_area7;
    wire               roi_overflow;

    // Deployment geometry: 16x16 half-resolution ROI (the same 32x32
    // full-res field as the original 32x32 half-res window), top-8 CCL
    // candidates, first score at frame 9.
    // THRESH=450 is calibrated for 12-bit camera frames (0..4095) at
    // 0.2 px/frame: worst-background per-pixel Pfa ~3.4e-6. The static C05
    // ROM demo has zero IIR score; a full 16-bit moving scene needs ~730.
    downstream_top #(
        .W(960), .H(448), .ALPHA_NUM(13), .ALPHA_SHIFT(8), .WARMUP_FRAMES(8),
        .FIRST_SCORE_FRAME(9), .ROI_W(16), .ROI_H(16), .N_ROI(8),
        .THRESH(27'sd450)
    ) u_ds (
        .clk(sys_clk), .rst_n(sys_rst_n),
        .in_valid(out_valid), .in_data(out_data),
        .in_x(out_x), .in_y(out_y), .frame_end(frame_end),
        .roi_frame_valid(roi_frame_valid), .roi_count(roi_count),
        .roi0_x(roi0_x), .roi0_y(roi0_y), .roi0_score(roi0_score),
        .roi1_x(roi1_x), .roi1_y(roi1_y), .roi1_score(roi1_score),
        .roi2_x(roi2_x), .roi2_y(roi2_y), .roi2_score(roi2_score),
        .roi3_x(roi3_x), .roi3_y(roi3_y), .roi3_score(roi3_score),
        .roi4_x(roi4_x), .roi4_y(roi4_y), .roi4_score(roi4_score),
        .roi5_x(roi5_x), .roi5_y(roi5_y), .roi5_score(roi5_score),
        .roi6_x(roi6_x), .roi6_y(roi6_y), .roi6_score(roi6_score),
        .roi7_x(roi7_x), .roi7_y(roi7_y), .roi7_score(roi7_score),
        .roi_w0(roi_w0), .roi_w1(roi_w1),
        .roi_w2(roi_w2), .roi_w3(roi_w3),
        .roi_w4(roi_w4), .roi_w5(roi_w5),
        .roi_w6(roi_w6), .roi_w7(roi_w7),
        .roi_h0(roi_h0), .roi_h1(roi_h1),
        .roi_h2(roi_h2), .roi_h3(roi_h3),
        .roi_h4(roi_h4), .roi_h5(roi_h5),
        .roi_h6(roi_h6), .roi_h7(roi_h7),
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

    // Latch the component metadata when the pack completes so the packet is
    // internally consistent even if the next CCL resolution starts.
    reg [8:0]  prx [0:7];
    reg [7:0]  pry [0:7];
    reg signed [31:0] prs [0:7];
    reg [7:0]  prw [0:7];
    reg [7:0]  prh [0:7];
    reg [15:0] pra [0:7];
    reg [31:0] prc [0:7];
    reg        pov;
    integer    li;
    always @(posedge sys_clk or negedge sys_rst_n) begin
        if (!sys_rst_n) begin
            for (li = 0; li < 8; li = li + 1) begin
                prx[li] <= 9'd0; pry[li] <= 8'd0; prs[li] <= 32'sd0;
                prw[li] <= 8'd0; prh[li] <= 8'd0; pra[li] <= 16'd0;
                prc[li] <= 32'd0;
            end
            pov <= 1'b0;
        end else if (roi_pack_done) begin
            prx[0] <= roi_pack_x0; pry[0] <= roi_pack_y0;
            prx[1] <= roi_pack_x1; pry[1] <= roi_pack_y1;
            prx[2] <= roi_pack_x2; pry[2] <= roi_pack_y2;
            prx[3] <= roi_pack_x3; pry[3] <= roi_pack_y3;
            prx[4] <= roi_pack_x4; pry[4] <= roi_pack_y4;
            prx[5] <= roi_pack_x5; pry[5] <= roi_pack_y5;
            prx[6] <= roi_pack_x6; pry[6] <= roi_pack_y6;
            prx[7] <= roi_pack_x7; pry[7] <= roi_pack_y7;
            prs[0] <= {{5{roi_pack_s0[26]}}, roi_pack_s0};
            prs[1] <= {{5{roi_pack_s1[26]}}, roi_pack_s1};
            prs[2] <= {{5{roi_pack_s2[26]}}, roi_pack_s2};
            prs[3] <= {{5{roi_pack_s3[26]}}, roi_pack_s3};
            prs[4] <= {{5{roi_pack_s4[26]}}, roi_pack_s4};
            prs[5] <= {{5{roi_pack_s5[26]}}, roi_pack_s5};
            prs[6] <= {{5{roi_pack_s6[26]}}, roi_pack_s6};
            prs[7] <= {{5{roi_pack_s7[26]}}, roi_pack_s7};
            prw[0] <= roi_w0[8] ? 8'd255 : roi_w0[7:0];
            prw[1] <= roi_w1[8] ? 8'd255 : roi_w1[7:0];
            prw[2] <= roi_w2[8] ? 8'd255 : roi_w2[7:0];
            prw[3] <= roi_w3[8] ? 8'd255 : roi_w3[7:0];
            prw[4] <= roi_w4[8] ? 8'd255 : roi_w4[7:0];
            prw[5] <= roi_w5[8] ? 8'd255 : roi_w5[7:0];
            prw[6] <= roi_w6[8] ? 8'd255 : roi_w6[7:0];
            prw[7] <= roi_w7[8] ? 8'd255 : roi_w7[7:0];
            prh[0] <= roi_h0; prh[1] <= roi_h1;
            prh[2] <= roi_h2; prh[3] <= roi_h3;
            prh[4] <= roi_h4; prh[5] <= roi_h5;
            prh[6] <= roi_h6; prh[7] <= roi_h7;
            pra[0] <= roi_area0[17:16] ? 16'hFFFF : roi_area0[15:0];
            pra[1] <= roi_area1[17:16] ? 16'hFFFF : roi_area1[15:0];
            pra[2] <= roi_area2[17:16] ? 16'hFFFF : roi_area2[15:0];
            pra[3] <= roi_area3[17:16] ? 16'hFFFF : roi_area3[15:0];
            pra[4] <= roi_area4[17:16] ? 16'hFFFF : roi_area4[15:0];
            pra[5] <= roi_area5[17:16] ? 16'hFFFF : roi_area5[15:0];
            pra[6] <= roi_area6[17:16] ? 16'hFFFF : roi_area6[15:0];
            pra[7] <= roi_area7[17:16] ? 16'hFFFF : roi_area7[15:0];
            prc[0] <= roi_pack_chk0; prc[1] <= roi_pack_chk1;
            prc[2] <= roi_pack_chk2; prc[3] <= roi_pack_chk3;
            prc[4] <= roi_pack_chk4; prc[5] <= roi_pack_chk5;
            prc[6] <= roi_pack_chk6; prc[7] <= roi_pack_chk7;
            pov <= roi_overflow;
        end
    end

    // The packet is emitted after the ROI packager readout (one frame after
    // detection); packager metadata/checksums stay stable until the next
    // capture ends.  Only metadata + checksums go over UART; the 16x16 pixel
    // stream stays on-chip for a future 100G/DDR backend.
    reg roi_led;
    always @(posedge sys_clk or negedge sys_rst_n) begin
        if (!sys_rst_n) roi_led <= 1'b0;
        else if (roi_pack_done) roi_led <= (roi_pack_count != 16'd0);
    end

    reg [7:0] tstate;
    reg [7:0] tsel;
    reg       send_req, tx_start;
    reg [7:0] tx_byte;
    wire      tx_busy;
    uart_tx #(.CLK_HZ(50_000_000), .BAUD(115200)) u_uart (
        .clk(sys_clk), .rst_n(sys_rst_n), .start(tx_start), .data(tx_byte),
        .tx(uart_txd), .busy(tx_busy)
    );

    // Packet, 138 bytes: A5 5D | frame_id 2B | roi_count 2B (bit15 = overflow) |
    //   8x {x 2B, y 2B, score 4B, w 1B, h 1B, area 2B} = 96B |
    //   8x checksum 4B = 32B | pack_crc 4B.
    // x/y are the ROI top-left in half-resolution coordinates.
    // At 115200 baud 138*10 bits = ~12 ms, below the 40 ms frame period.
    reg [7:0] pkt_byte_r;
    reg [2:0] pri;
    reg [3:0] poff;
    reg [31:0] ptmp;
    reg [31:0] parea;
    always @* begin
        pkt_byte_r = 8'h00;
        pri = 3'd0;
        poff = 4'd0;
        ptmp = 32'd0;
        parea = 32'd0;
        if (tsel == 8'd0)
            pkt_byte_r = 8'hA5;
        else if (tsel == 8'd1)
            pkt_byte_r = 8'h5D;
        else if (tsel == 8'd2)
            pkt_byte_r = roi_pack_frame_id[15:8];
        else if (tsel == 8'd3)
            pkt_byte_r = roi_pack_frame_id[7:0];
        else if (tsel == 8'd4)
            pkt_byte_r = roi_pack_count[15:8] | {7'd0, pov};
        else if (tsel == 8'd5)
            pkt_byte_r = roi_pack_count[7:0];
        else if (tsel < 8'd102) begin
            pri = (tsel - 8'd6) / 8'd12;
            poff = (tsel - 8'd6) % 8'd12;
            ptmp = prs[pri];
            parea = {16'd0, pra[pri]};
            case (poff)
                4'd0: pkt_byte_r = prx[pri] >> 8;
                4'd1: pkt_byte_r = prx[pri];
                4'd2: pkt_byte_r = 8'd0;
                4'd3: pkt_byte_r = pry[pri];
                4'd4: pkt_byte_r = ptmp[31:24];
                4'd5: pkt_byte_r = ptmp[23:16];
                4'd6: pkt_byte_r = ptmp[15:8];
                4'd7: pkt_byte_r = ptmp[7:0];
                4'd8: pkt_byte_r = prw[pri];
                4'd9: pkt_byte_r = prh[pri];
                4'd10: pkt_byte_r = parea[15:8];
                default: pkt_byte_r = parea[7:0];
            endcase
        end else if (tsel < 8'd134) begin
            pri = (tsel - 8'd102) >> 2;
            poff = (tsel - 8'd102) & 4'd3;
            ptmp = prc[pri];
            case (poff)
                4'd0: pkt_byte_r = ptmp[31:24];
                4'd1: pkt_byte_r = ptmp[23:16];
                4'd2: pkt_byte_r = ptmp[15:8];
                default: pkt_byte_r = ptmp[7:0];
            endcase
        end else begin
            ptmp = roi_pack_crc;
            case (tsel[1:0])
                2'd0: pkt_byte_r = ptmp[31:24];
                2'd1: pkt_byte_r = ptmp[23:16];
                2'd2: pkt_byte_r = ptmp[15:8];
                default: pkt_byte_r = ptmp[7:0];
            endcase
        end
    end

    always @(posedge sys_clk or negedge sys_rst_n) begin
        if (!sys_rst_n) begin
            tstate <= 8'd0; tsel <= 8'd0;
            send_req <= 1'b0; tx_start <= 1'b0; tx_byte <= 8'd0;
        end else begin
            tx_start <= 1'b0;
            if (roi_pack_done) send_req <= 1'b1;
            case (tstate)
                8'd0: if (send_req) begin send_req <= 1'b0; tsel <= 8'd0; tstate <= 8'd1; end
                8'd1: if (!tx_busy) begin
                    tx_byte <= pkt_byte_r; tx_start <= 1'b1; tstate <= 8'd2;
                end
                8'd2: if (tx_busy) tstate <= 8'd3;
                8'd3: if (!tx_busy) begin
                    if (tsel == 8'd137) tstate <= 8'd0;
                    else begin tsel <= tsel + 1'b1; tstate <= 8'd1; end
                end
                default: tstate <= 8'd0;
            endcase
        end
    end

    reg [24:0] hb;
    always @(posedge sys_clk or negedge sys_rst_n) begin
        if (!sys_rst_n) hb <= 25'd0;
        else hb <= hb + 1'b1;
    end
    assign led[0] = hb[24];
    assign led[1] = roi_led;
    assign led[2] = tx_busy;
    assign led[3] = frame_end;
endmodule
