`timescale 1ns/1ps
module tb_quad_board;
    reg sys_clk = 0, rst_n = 0, key0 = 0;
    always #10 sys_clk = ~sys_clk;  // 50 MHz
    wire [3:0] led;
    wire uart_txd;

    board_quad_top u_dut (
        .sys_clk(sys_clk), .sys_rst_n(rst_n), .key0(key0),
        .led(led), .uart_txd(uart_txd)
    );

    // 115200 baud, 50 MHz / 115200 = 434 clocks per bit
    localparam integer BIT = 434;
    reg [1:0] rxstate = 0;
    integer cnt = 0, bitn = 0;
    reg [7:0] shift = 0;
    reg [7:0] pkt [0:13];
    integer pidx = 0;
    integer pkts = 0;
    integer bad = 0;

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
                        if (pidx == 13) begin
                            $display("QPKT f=%0d g_r=%02x%02x g_b=%02x%02x ae=%02x%02x chk=%02x%02x%02x%02x",
                                {pkt[2], pkt[3]}, pkt[4], pkt[5], pkt[6], pkt[7],
                                pkt[8], pkt[9], pkt[10], pkt[11], pkt[12], shift);
                            if (({pkt[2], pkt[3]} == 16'd1) && ({pkt[10], pkt[11], pkt[12], shift} != 32'hF7C9DEA1)) begin
                                $display("QCHK_MISMATCH %08x", {pkt[10], pkt[11], pkt[12], shift});
                                bad <= bad + 1;
                            end
                            if (pkt[0] != 8'hA5 || pkt[1] != 8'h5C) bad <= bad + 1;
                            pkts <= pkts + 1;
                            pidx <= 0;
                            if (pkts >= 1) begin
                                $display("QBOARD_DONE bad=%0d", bad);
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
        #200_000_000;
        $display("QBOARD_TIMEOUT pkts=%0d", pkts);
        $finish;
    end
endmodule
