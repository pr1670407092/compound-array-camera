`timescale 1ns/1ps
module board_top (
    input  wire       sys_clk,
    input  wire       sys_rst_n,
    input  wire       key0,
    output wire [3:0] led,
    output wire       uart_txd
);
    wire        out_valid;
    wire [15:0] out_data;
    wire [9:0]  out_x;
    wire [8:0]  out_y;
    wire        frame_end;
    wire [39:0] ae_sum;
    wire [17:0] ae_count;
    wire        ae_done;
    wire [15:0] gain_now;

    wire ae_en;
    debounce_toggle #(.N(20)) u_key (
        .clk(sys_clk), .rst_n(sys_rst_n), .key_in(key0), .out(ae_en)
    );

    chain_top #(
        .W(512), .H(256), .OVERLAP(64),
        .OFF_LX(0), .OFF_LY(0), .OFF_RX(3), .OFF_RY(2),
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
        .PG_L(4096), .PO_L(0), .PG_R(4096), .PO_R(0),
        .WGT_FILE("G:/python-G/phd/photo/py/data/board/C05/feather_w.mem")
    ) u_chain (
        .clk(sys_clk), .rst_n(sys_rst_n), .run(1'b1), .ae_en(ae_en), .gain_q12(16'h1000),
        .out_valid(out_valid), .out_data(out_data), .out_x(out_x), .out_y(out_y),
        .frame_end(frame_end), .ae_sum(ae_sum), .ae_count(ae_count), .ae_done(ae_done),
        .ae_gain(gain_now)
    );

    reg [31:0] chk;
    reg [31:0] chk_lat;
    reg [15:0] frame_lat;
    reg [15:0] gain_lat;
    reg [31:0] sum_lat;
    reg [15:0] frame_id;
    reg        frame_led;

    always @(posedge sys_clk or negedge sys_rst_n) begin
        if (!sys_rst_n) begin
            chk <= 0;
            chk_lat <= 0;
            frame_lat <= 0;
            gain_lat <= 0;
            sum_lat <= 0;
            frame_id <= 0;
            frame_led <= 0;
        end else begin
            if (out_valid) chk <= chk + out_data;
            if (frame_end) begin
                chk_lat <= chk;
                frame_lat <= frame_id;
                gain_lat <= gain_now;
                sum_lat <= ae_sum[31:0];
                frame_id <= frame_id + 1;
                frame_led <= ~frame_led;
                chk <= 0;
            end
        end
    end

    reg [1:0]  tstate;
    reg [3:0]  tsel;
    reg        send_req;
    reg        tx_start;
    reg [7:0]  tx_byte;
    wire       tx_busy;

    uart_tx #(.CLK_HZ(50_000_000), .BAUD(115200)) u_uart (
        .clk(sys_clk), .rst_n(sys_rst_n), .start(tx_start), .data(tx_byte),
        .tx(uart_txd), .busy(tx_busy)
    );

    function [7:0] pkt_byte;
        input [3:0] idx;
        begin
            case (idx)
                4'd0:  pkt_byte = 8'hA5;
                4'd1:  pkt_byte = 8'h5A;
                4'd2:  pkt_byte = frame_lat[15:8];
                4'd3:  pkt_byte = frame_lat[7:0];
                4'd4:  pkt_byte = chk_lat[31:24];
                4'd5:  pkt_byte = chk_lat[23:16];
                4'd6:  pkt_byte = chk_lat[15:8];
                4'd7:  pkt_byte = chk_lat[7:0];
                4'd8:  pkt_byte = gain_lat[15:8];
                4'd9:  pkt_byte = gain_lat[7:0];
                4'd10: pkt_byte = sum_lat[31:24];
                4'd11: pkt_byte = sum_lat[23:16];
                4'd12: pkt_byte = sum_lat[15:8];
                4'd13: pkt_byte = sum_lat[7:0];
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
                2'd0: begin
                    if (send_req) begin
                        send_req <= 0;
                        tsel <= 0;
                        tstate <= 2'd1;
                    end
                end
                2'd1: begin
                    if (!tx_busy) begin
                        tx_byte <= pkt_byte(tsel);
                        tx_start <= 1;
                        tstate <= 2'd2;
                    end
                end
                2'd2: begin
                    if (tx_busy) tstate <= 2'd3;
                end
                2'd3: begin
                    if (!tx_busy) begin
                        if (tsel == 4'd13) tstate <= 2'd0;
                        else begin
                            tsel <= tsel + 1;
                            tstate <= 2'd1;
                        end
                    end
                end
            endcase
        end
    end

    reg [24:0] hb;
    always @(posedge sys_clk or negedge sys_rst_n) begin
        if (!sys_rst_n) hb <= 0;
        else hb <= hb + 1;
    end

    assign led[0] = hb[24];
    assign led[1] = ae_en;
    assign led[2] = tx_busy;
    assign led[3] = frame_led;
endmodule
