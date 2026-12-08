`timescale 1ns/1ps
// Bayer RGGB four-phase statistics: exact sums/counts/clip plus a 256-bin
// histogram per phase for Shades-of-Gray. 2 cycles per accepted pixel.
// RAM write/read are in dedicated clocked always blocks (no async reset) so
// Vivado can infer block RAM; this was the main synthesis fix.
module awb_stats #(
    parameter integer W = 128,
    parameter integer H = 128,
    parameter         POW_FILE = "pow6_lut.mem"
)(
    input  wire        clk,
    input  wire        rst_n,
    input  wire        in_valid,
    input  wire [15:0] in_data,
    input  wire [9:0]  in_x,
    input  wire [8:0]  in_y,
    input  wire        frame_end,
    output wire        in_ready,
    output wire        busy,
    output reg  [39:0] sum_r, sum_gr, sum_gb, sum_b,
    output reg  [23:0] cnt_r, cnt_gr, cnt_gb, cnt_b,
    output reg  [23:0] clip_r, clip_gr, clip_gb, clip_b,
    output reg  [63:0] sog_sum_r, sog_sum_gr, sog_sum_gb, sog_sum_b,
    output reg  [23:0] sog_cnt_r, sog_cnt_gr, sog_cnt_gb, sog_cnt_b,
    output reg  [15:0] wp_r, wp_gr, wp_gb, wp_b,
    output reg         done
);
    // Research valid-pixel mask x<0.98 / x>0.002 in 16-bit DN: 64225 / 131.
    localparam CLIP_DN = 16'hFAE1;
    localparam DARK_DN = 16'h0083;

    (* ram_style = "block" *) reg [15:0] h0 [0:255];
    (* ram_style = "block" *) reg [15:0] h1 [0:255];
    (* ram_style = "block" *) reg [15:0] h2 [0:255];
    (* ram_style = "block" *) reg [15:0] h3 [0:255];
    (* rom_style = "distributed" *) reg [47:0] pow_lut [0:255];
    initial $readmemh(POW_FILE, pow_lut);

    integer i;
    reg [39:0] s [0:3];
    reg [23:0] c [0:3];
    reg [23:0] cl [0:3];

    reg [1:0]  st;
    reg [1:0]  ph_r;
    reg [7:0]  bin_r;
    reg        fe_pending;

    wire [1:0] phase = {in_y[0], in_x[0]};  // 00 R, 01 Gr, 10 Gb, 11 B
    wire [7:0] bin = in_data[15:8];

    reg [2:0]  calc_state;
    reg [1:0]  calc_ph;
    reg [7:0]  calc_bin;
    reg [63:0] calc_acc;
    reg [23:0] calc_cnt;
    reg [47:0] calc_pow;
    reg        wp_hit;

    reg [10:0] clr_cnt;
    reg        clr_done;
    reg [15:0] ram_q;

    // Combinational write port: one-cycle pulse exactly in the write cycle.
    wire       we    = (!clr_done) || (st == 1) || (calc_state == 3'd2);
    wire [1:0] wph   = (!clr_done) ? clr_cnt[9:8] : ((st == 1) ? ph_r : calc_ph);
    wire [7:0] waddr = (!clr_done) ? clr_cnt[7:0] : ((st == 1) ? bin_r : calc_bin);
    wire [15:0] wdata = (!clr_done) ? 16'd0 : ((st == 1) ? (ram_q + 1) : 16'd0);

    wire [1:0]  rd_ph   = (calc_state != 0) ? calc_ph : phase;
    wire [7:0]  rd_addr = (calc_state != 0) ? calc_bin : bin;
    wire        rd_en   = (calc_state != 0) ? (calc_state == 3'd1) : (in_valid && in_ready);
    wire [23:0] calc_total = (calc_ph == 2'd0) ? cnt_r :
                             (calc_ph == 2'd1) ? cnt_gr :
                             (calc_ph == 2'd2) ? cnt_gb : cnt_b;

    always @(posedge clk) begin
        if (we) begin
            case (wph)
                2'd0: h0[waddr] <= wdata;
                2'd1: h1[waddr] <= wdata;
                2'd2: h2[waddr] <= wdata;
                default: h3[waddr] <= wdata;
            endcase
        end
    end

    always @(posedge clk) begin
        if (rd_en) begin
            case (rd_ph)
                2'd0: ram_q <= h0[rd_addr];
                2'd1: ram_q <= h1[rd_addr];
                2'd2: ram_q <= h2[rd_addr];
                default: ram_q <= h3[rd_addr];
            endcase
        end
    end

    assign busy = (calc_state != 0) || !clr_done;
    assign in_ready = (st == 0) && !fe_pending && (calc_state == 0) && clr_done;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            st <= 0; ph_r <= 0; bin_r <= 0; fe_pending <= 0;
            for (i = 0; i < 4; i = i + 1) begin s[i] <= 0; c[i] <= 0; cl[i] <= 0; end
            sum_r <= 0; sum_gr <= 0; sum_gb <= 0; sum_b <= 0;
            cnt_r <= 0; cnt_gr <= 0; cnt_gb <= 0; cnt_b <= 0;
            clip_r <= 0; clip_gr <= 0; clip_gb <= 0; clip_b <= 0;
            sog_sum_r <= 0; sog_sum_gr <= 0; sog_sum_gb <= 0; sog_sum_b <= 0;
            sog_cnt_r <= 0; sog_cnt_gr <= 0; sog_cnt_gb <= 0; sog_cnt_b <= 0;
            wp_r <= 0; wp_gr <= 0; wp_gb <= 0; wp_b <= 0;
            calc_state <= 0; calc_ph <= 0; calc_bin <= 0; calc_acc <= 0; calc_cnt <= 0;
            calc_pow <= 0; wp_hit <= 0; done <= 0;
            clr_cnt <= 0; clr_done <= 0;
        end else begin
            done <= 0;

            if (!clr_done) begin
                if (clr_cnt == 11'd1023) clr_done <= 1;
                else clr_cnt <= clr_cnt + 1;
            end else begin
                st <= 0;
                if (in_valid && in_ready) begin
                    if (in_data >= CLIP_DN) begin
                        cl[phase] <= cl[phase] + 1;
                    end else if (in_data > DARK_DN) begin
                        s[phase] <= s[phase] + in_data;
                        c[phase] <= c[phase] + 1;
                        ph_r <= phase;
                        bin_r <= bin;
                        st <= 1;
                    end
                end

                if (frame_end) begin
                    sum_r <= s[0]; sum_gr <= s[1]; sum_gb <= s[2]; sum_b <= s[3];
                    cnt_r <= c[0]; cnt_gr <= c[1]; cnt_gb <= c[2]; cnt_b <= c[3];
                    clip_r <= cl[0]; clip_gr <= cl[1]; clip_gb <= cl[2]; clip_b <= cl[3];
                    fe_pending <= 1;
                    for (i = 0; i < 4; i = i + 1) begin s[i] <= 0; c[i] <= 0; cl[i] <= 0; end
                end

                case (calc_state)
                    3'd0: begin
                        if (fe_pending && (st == 0)) begin
                            fe_pending <= 0;
                            calc_ph <= 0; calc_bin <= 0; calc_acc <= 0; calc_cnt <= 0;
                            wp_hit <= 0;
                            calc_state <= 1;
                        end
                    end
                    3'd1: begin
                        calc_pow <= pow_lut[calc_bin];
                        calc_state <= 2;
                    end
                    3'd2: begin
                        calc_acc <= calc_acc + ram_q * calc_pow;
                        calc_cnt <= calc_cnt + ram_q;
                        if (!wp_hit && ((calc_cnt + ram_q) * 100 >= calc_total * 99)) begin
                            case (calc_ph)
                                2'd0: wp_r <= {calc_bin, 8'd0} + calc_bin;
                                2'd1: wp_gr <= {calc_bin, 8'd0} + calc_bin;
                                2'd2: wp_gb <= {calc_bin, 8'd0} + calc_bin;
                                default: wp_b <= {calc_bin, 8'd0} + calc_bin;
                            endcase
                            wp_hit <= 1;
                        end
                        if (calc_bin == 8'd255) begin
                            case (calc_ph)
                                2'd0: begin sog_sum_r <= calc_acc + ram_q * calc_pow; sog_cnt_r <= calc_cnt + ram_q; end
                                2'd1: begin sog_sum_gr <= calc_acc + ram_q * calc_pow; sog_cnt_gr <= calc_cnt + ram_q; end
                                2'd2: begin sog_sum_gb <= calc_acc + ram_q * calc_pow; sog_cnt_gb <= calc_cnt + ram_q; end
                                default: begin sog_sum_b <= calc_acc + ram_q * calc_pow; sog_cnt_b <= calc_cnt + ram_q; end
                            endcase
                            calc_acc <= 0; calc_cnt <= 0; calc_bin <= 0;
                            wp_hit <= 0;
                            if (calc_ph == 2'd3) begin
                                calc_state <= 3;
                                done <= 1;
                            end else begin
                                calc_ph <= calc_ph + 1;
                                calc_state <= 1;
                            end
                        end else begin
                            calc_bin <= calc_bin + 1;
                            calc_state <= 1;
                        end
                    end
                    3'd3: begin
                        done <= 1;
                        calc_state <= 0;
                    end
                    default: calc_state <= 0;
                endcase
            end
        end
    end
endmodule
