`timescale 1ns/1ps
module board_hires_top (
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

    hires_top u_hires (
        .clk(sys_clk), .rst_n(sys_rst_n), .start(1'b1),
        .out_valid(out_valid), .out_data(out_data),
        .out_x(out_x), .out_y(out_y), .frame_end(frame_end)
    );

    reg [31:0] chk, chk_lat;
    reg [15:0] frame_id;
    reg        frame_led;
    always @(posedge sys_clk or negedge sys_rst_n) begin
        if (!sys_rst_n) begin
            chk <= 0; chk_lat <= 0; frame_id <= 0; frame_led <= 0;
        end else begin
            if (out_valid) chk <= chk + out_data;
            if (frame_end) begin
                chk_lat <= chk;
                chk <= 0;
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
                4'd1: pkt_byte = 8'h5B;
                4'd2: pkt_byte = frame_id[15:8];
                4'd3: pkt_byte = frame_id[7:0];
                4'd4: pkt_byte = chk_lat[31:24];
                4'd5: pkt_byte = chk_lat[23:16];
                4'd6: pkt_byte = chk_lat[15:8];
                4'd7: pkt_byte = chk_lat[7:0];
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
                3'd0: if (send_req) begin
                    send_req <= 0; tsel <= 0; tstate <= 3'd1;
                end
                3'd1: if (!tx_busy) begin
                    tx_byte <= pkt_byte(tsel);
                    tx_start <= 1;
                    tstate <= 3'd2;
                end
                3'd2: if (tx_busy) tstate <= 3'd3;
                3'd3: if (!tx_busy) begin
                    if (tsel == 4'd7) tstate <= 3'd0;
                    else begin tsel <= tsel + 1; tstate <= 3'd1; end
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
