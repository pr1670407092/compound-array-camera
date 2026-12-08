`timescale 1ns/1ps
module board_unified_top #(
    parameter L_FILE = "G:/python-G/phd/photo/py/data/board/C05/laneL.mem",
    parameter R_FILE = "G:/python-G/phd/photo/py/data/board/C05/laneR.mem",
    parameter DL_FILE = "G:/python-G/phd/photo/py/data/board/C05/deadL.mem",
    parameter DR_FILE = "G:/python-G/phd/photo/py/data/board/C05/deadR.mem",
    parameter LB_FILE = "G:/python-G/phd/photo/py/data/board/C05/nucbL.mem",
    parameter LG_FILE = "G:/python-G/phd/photo/py/data/board/C05/nucgL.mem",
    parameter RB_FILE = "G:/python-G/phd/photo/py/data/board/C05/nucbR.mem",
    parameter RG_FILE = "G:/python-G/phd/photo/py/data/board/C05/nucgR.mem",
    parameter VL_FILE = "G:/python-G/phd/photo/py/data/board/C05/vmapL.mem",
    parameter VR_FILE = "G:/python-G/phd/photo/py/data/board/C05/vmapR.mem",
    parameter WGT_FILE = "G:/python-G/phd/photo/py/data/board/C05/feather_w.mem",
    parameter POW_FILE = "G:/python-G/phd/photo/py/data/a3bench/rtl/math/pow6_lut.mem",
    parameter LOG_FILE = "G:/python-G/phd/photo/py/data/a3bench/rtl/math/log2_lut.mem",
    parameter EXP_FILE = "G:/python-G/phd/photo/py/data/a3bench/rtl/math/exp2_lut.mem",
    parameter integer PG_L = 4096,
    parameter integer PO_L = 0,
    parameter integer PG_R = 4096,
    parameter integer PO_R = 0
)(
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

    unified_top #(
        .W(512), .H(256), .OVERLAP(64),
        .L_FILE(L_FILE),
        .R_FILE(R_FILE),
        .DL_FILE(DL_FILE),
        .DR_FILE(DR_FILE),
        .LB_FILE(LB_FILE),
        .LG_FILE(LG_FILE),
        .RB_FILE(RB_FILE),
        .RG_FILE(RG_FILE),
        .VL_FILE(VL_FILE),
        .VR_FILE(VR_FILE),
        .WGT_FILE(WGT_FILE),
        .POW_FILE(POW_FILE),
        .LOG_FILE(LOG_FILE),
        .EXP_FILE(EXP_FILE),
        .PG_L(PG_L), .PO_L(PO_L), .PG_R(PG_R), .PO_R(PO_R)
    ) u_unified (
        .clk(sys_clk), .rst_n(sys_rst_n),
        .out_valid(out_valid), .out_data(out_data), .out_x(out_x), .out_y(out_y),
        .frame_end(frame_end), .g_r_mon(g_r_mon), .g_b_mon(g_b_mon),
        .ae_gain_mon(ae_gain_mon), .fv_mon(fv_mon)
    );

    reg [31:0] chk, chk_lat;
    reg [15:0] frame_id, g_r_lat, g_b_lat, ae_lat;
    reg        frame_led;
    always @(posedge sys_clk or negedge sys_rst_n) begin
        if (!sys_rst_n) begin
            chk <= 0; chk_lat <= 0; frame_id <= 0;
            g_r_lat <= 0; g_b_lat <= 0; ae_lat <= 0; frame_led <= 0;
        end else begin
            if (out_valid) chk <= chk + out_data;
            if (frame_end) begin
                // frame_end is asserted with the final pixel's out_valid; that
                // pixel is not in chk yet (nonblocking), so add it explicitly.
                chk_lat <= chk + (out_valid ? out_data : 16'd0);
                chk <= 0;
                g_r_lat <= g_r_mon; g_b_lat <= g_b_mon; ae_lat <= ae_gain_mon;
                frame_id <= frame_id + 1;
                frame_led <= ~frame_led;
            end
        end
    end

    reg [2:0] tstate;
    reg [3:0] tsel;
    reg       send_req, tx_start;
    reg [7:0] tx_byte;
    wire      tx_busy;
    uart_tx #(.CLK_HZ(50_000_000), .BAUD(115200)) u_uart (
        .clk(sys_clk), .rst_n(sys_rst_n), .start(tx_start), .data(tx_byte),
        .tx(uart_txd), .busy(tx_busy)
    );

    function [7:0] pkt_byte;
        input [3:0] idx;
        begin
            case (idx)
                4'd0: pkt_byte = 8'hA5;
                4'd1: pkt_byte = 8'h5C;
                4'd2: pkt_byte = frame_id[15:8];
                4'd3: pkt_byte = frame_id[7:0];
                4'd4: pkt_byte = g_r_lat[15:8];
                4'd5: pkt_byte = g_r_lat[7:0];
                4'd6: pkt_byte = g_b_lat[15:8];
                4'd7: pkt_byte = g_b_lat[7:0];
                4'd8: pkt_byte = ae_lat[15:8];
                4'd9: pkt_byte = ae_lat[7:0];
                4'd10: pkt_byte = chk_lat[31:24];
                4'd11: pkt_byte = chk_lat[23:16];
                4'd12: pkt_byte = chk_lat[15:8];
                4'd13: pkt_byte = chk_lat[7:0];
                default: pkt_byte = 8'h00;
            endcase
        end
    endfunction

    always @(posedge sys_clk or negedge sys_rst_n) begin
        if (!sys_rst_n) begin
            tstate <= 0; tsel <= 0; send_req <= 0; tx_start <= 0; tx_byte <= 0;
        end else begin
            tx_start <= 0;
            if (frame_end) send_req <= 1;
            case (tstate)
                3'd0: if (send_req) begin send_req <= 0; tsel <= 0; tstate <= 1; end
                3'd1: if (!tx_busy) begin
                    tx_byte <= pkt_byte(tsel); tx_start <= 1; tstate <= 2;
                end
                3'd2: if (tx_busy) tstate <= 3;
                3'd3: if (!tx_busy) begin
                    if (tsel == 4'd13) tstate <= 0;
                    else begin tsel <= tsel + 1; tstate <= 1; end
                end
                default: tstate <= 0;
            endcase
        end
    end

    reg [24:0] hb;
    always @(posedge sys_clk or negedge sys_rst_n) begin
        if (!sys_rst_n) hb <= 0;
        else hb <= hb + 1;
    end
    assign led[0] = hb[24];
    assign led[1] = frame_led;
    assign led[2] = tx_busy;
    assign led[3] = frame_end;
endmodule
