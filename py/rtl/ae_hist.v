`timescale 1ns/1ps
// 256-bin luma histogram + exact sum/count/clip/under, 2 cycles per pixel.
// Dedicated clocked RAM read/write (no async reset) for BRAM inference.
module ae_hist (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        in_valid,
    input  wire [15:0] in_data,
    input  wire        frame_end,
    output wire        in_ready,
    output wire        busy,
    output reg  [39:0] sum,
    output reg  [23:0] count,
    output reg  [23:0] clip_cnt,
    output reg  [23:0] under_cnt,
    output reg  [15:0] p50_q16,
    output reg  [15:0] p99_q16,
    output reg         done
);
    localparam CLIP_DN = 16'hF000;
    localparam UNDER_DN = 16'h0400;

    (* ram_style = "block" *) reg [23:0] hist [0:255];

    reg [39:0] s;
    reg [23:0] c, cl, un;
    reg [1:0]  st;
    reg [7:0]  bin_r;
    reg        fe_pending;

    reg [2:0]  sc;
    reg [7:0]  scan_bin;
    reg [23:0] cum;
    reg        p50_hit, p99_hit;

    reg        clr_done;
    reg [7:0]  clr_cnt;
    reg [23:0] ram_q;

    wire       we    = (!clr_done) || (st == 1) || (sc == 3'd2);
    wire [7:0] waddr = (!clr_done) ? clr_cnt : ((st == 1) ? bin_r : scan_bin);
    wire [23:0] wdata = (!clr_done) ? 24'd0 : ((st == 1) ? (ram_q + 1) : 24'd0);

    wire [7:0] rd_addr = (sc != 0) ? scan_bin : in_data[15:8];
    wire       rd_en   = (sc != 0) ? (sc == 3'd1) : (in_valid && in_ready);

    always @(posedge clk) begin
        if (we) hist[waddr] <= wdata;
    end

    always @(posedge clk) begin
        if (rd_en) ram_q <= hist[rd_addr];
    end

    assign busy = (sc != 0) || !clr_done;
    assign in_ready = (st == 0) && (sc == 0) && !fe_pending && clr_done;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            s <= 0; c <= 0; cl <= 0; un <= 0;
            st <= 0; bin_r <= 0; fe_pending <= 0;
            sum <= 0; count <= 0; clip_cnt <= 0; under_cnt <= 0;
            p50_q16 <= 0; p99_q16 <= 0; done <= 0;
            sc <= 0; scan_bin <= 0; cum <= 0; p50_hit <= 0; p99_hit <= 0;
            clr_done <= 0; clr_cnt <= 0;
        end else begin
            done <= 0;
            if (!clr_done) begin
                if (clr_cnt == 8'd255) clr_done <= 1;
                else clr_cnt <= clr_cnt + 1;
            end else begin
                st <= 0;
                if (in_valid && in_ready) begin
                    s <= s + in_data;
                    c <= c + 1;
                    if (in_data >= CLIP_DN) cl <= cl + 1;
                    if (in_data <= UNDER_DN) un <= un + 1;
                    bin_r <= in_data[15:8];
                    st <= 1;
                end

                if (frame_end) begin
                    sum <= s; count <= c; clip_cnt <= cl; under_cnt <= un;
                    fe_pending <= 1;
                    s <= 0; c <= 0; cl <= 0; un <= 0;
                end

                case (sc)
                    3'd0: begin
                        if (fe_pending && (st == 0)) begin
                            fe_pending <= 0;
                            scan_bin <= 0; cum <= 0; p50_hit <= 0; p99_hit <= 0;
                            sc <= 1;
                        end
                    end
                    3'd1: begin
                        sc <= 2;
                    end
                    3'd2: begin
                        cum <= cum + ram_q;
                        if (!p50_hit && ((cum + ram_q) * 100 >= count * 50)) begin
                            p50_q16 <= {scan_bin, 8'd0} + scan_bin;
                            p50_hit <= 1;
                        end
                        if (!p99_hit && ((cum + ram_q) * 100 >= count * 99)) begin
                            p99_q16 <= {scan_bin, 8'd0} + scan_bin;
                            p99_hit <= 1;
                        end
                        if (scan_bin == 8'd255) begin
                            done <= 1;
                            sc <= 3;
                        end else begin
                            scan_bin <= scan_bin + 1;
                            sc <= 1;
                        end
                    end
                    3'd3: begin
                        done <= 0;
                        sc <= 0;
                    end
                    default: sc <= 0;
                endcase
            end
        end
    end
endmodule
