`timescale 1ns/1ps
module tb_a3;
    localparam BAYER = "G:/python-G/phd/photo/py/data/a3bench/rtl/awb/bayer.mem";
    localparam POWF  = "G:/python-G/phd/photo/py/data/a3bench/rtl/math/pow6_lut.mem";
    localparam LOGF  = "G:/python-G/phd/photo/py/data/a3bench/rtl/math/log2_lut.mem";
    localparam EXPF  = "G:/python-G/phd/photo/py/data/a3bench/rtl/math/exp2_lut.mem";

    reg sys_clk = 0, rst_n = 0, key0 = 0;
    always #10 sys_clk = ~sys_clk;  // 50 MHz
    wire [3:0] led;
    wire uart_txd;

    a3_top #(
        .W(128), .H(128), .BAYER_FILE(BAYER), .POW_FILE(POWF),
        .LOG_FILE(LOGF), .EXP_FILE(EXPF), .KEY_N(2)
    ) u_dut (
        .sys_clk(sys_clk), .sys_rst_n(rst_n), .key0(key0), .led(led), .uart_txd(uart_txd)
    );

    // 115200 baud receiver, 50 MHz / 115200 = 434 clocks per bit
    localparam integer BIT = 434;
    reg [1:0] rxstate = 0;
    integer cnt = 0, bitn = 0;
    reg [7:0] shift = 0;
    reg [7:0] pkt [0:23];
    integer pidx = 0;
    integer pkts = 0;

    always @(posedge sys_clk) begin
        if (!rst_n) begin
            rxstate <= 0; cnt <= 0; bitn <= 0; shift <= 0; pidx <= 0;
        end else begin
            case (rxstate)
                2'd0: if (!uart_txd) begin rxstate <= 1; cnt <= 0; end
                2'd1: begin
                    cnt <= cnt + 1;
                    if (cnt == BIT / 2) begin rxstate <= 2; cnt <= 0; bitn <= 0; end
                end
                2'd2: begin
                    cnt <= cnt + 1;
                    if (cnt == BIT) begin
                        cnt <= 0;
                        shift[bitn] <= uart_txd;
                        if (bitn == 7) rxstate <= 3;
                        else bitn <= bitn + 1;
                    end
                end
                2'd3: begin
                    cnt <= cnt + 1;
                    if (cnt == BIT) begin
                        cnt <= 0;
                        pkt[pidx] <= shift;
                        pidx <= pidx + 1;
                        if (pidx == 23) begin
                            $display("A3_PKT f=%0d g_r=%02x%02x g_b=%02x%02x ae=%02x%02x sum=%02x%02x%02x%02x p50=%02x%02x p99=%02x%02x clip=%02x%02x chk=%02x%02x%02x%02x",
                                {pkt[2], pkt[3]}, pkt[4], pkt[5], pkt[6], pkt[7], pkt[8], pkt[9],
                                pkt[10], pkt[11], pkt[12], pkt[13], pkt[14], pkt[15],
                                pkt[16], pkt[17], pkt[18], pkt[19], pkt[20], pkt[21], pkt[22], shift);
                            $display("A3_PACKET_DONE");
                            pidx <= 0;
                            pkts <= pkts + 1;
                            if (pkts >= 2) begin
                                $display("A3_DONE");
                                $finish;
                            end
                        end
                        rxstate <= 0;
                    end
                end
            endcase
        end
    end

    initial begin
        rst_n = 0;
        repeat (20) @(posedge sys_clk);
        rst_n = 1;
        repeat (10) @(posedge sys_clk);
        key0 = 1;
        repeat (20) @(posedge sys_clk);
        key0 = 0;
        #8_000_000;
        $display("A3_TIMEOUT");
        $finish;
    end
endmodule
