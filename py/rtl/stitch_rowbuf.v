`timescale 1ns/1ps
module stitch_rowbuf #(
    parameter integer W = 512,
    parameter integer OVERLAP = 64,
    parameter         WGT_FILE = "feather_w.mem"
)(
    input  wire        clk,
    input  wire        rst_n,
    input  wire        run,
    input  wire        preload,
    input  wire [8:0]  y,
    input  wire        l_valid,
    input  wire [15:0] l_data,
    input  wire [9:0]  l_x,
    input  wire        r_valid,
    input  wire [15:0] r_data,
    input  wire [9:0]  r_x,
    output reg         src_start,
    output reg         preload_done,
    output reg         out_valid,
    output reg  [15:0] out_data,
    output reg  [9:0]  out_x,
    output reg  [8:0]  out_y,
    output reg         row_done,
    output wire        pause
);
    localparam integer WOUT = 2 * W - OVERLAP;
    localparam integer PRELOAD_CYCLES = 600;

    (* ram_style = "distributed" *) reg [15:0] rowL [0:W-1];
    (* ram_style = "distributed" *) reg [15:0] rowR [0:W-1];
    reg [16:0] wgt  [0:OVERLAP-1];
    initial $readmemh(WGT_FILE, wgt);

    reg [1:0] state;
    assign pause = (state == 2);
    integer   lc, rc, c, pc;
    reg [9:0] t;
    reg [9:0] t_r;
    reg [8:0] y_r;
    reg       p_valid;
    reg [15:0] lq_r, rq_r;
    reg [16:0] wq_r;
    reg [15:0] lv, rv;
    reg signed [17:0] diff;
    reg signed [47:0] blend2;

    wire [8:0]  l_i = (t < W) ? t[8:0] : 9'd0;
    wire [9:0]  r_i = (t >= (W - OVERLAP)) ? (t - (W - OVERLAP)) : 10'd0;
    wire [15:0] rowL_q = rowL[l_i];
    wire [15:0] rowR_q = rowR[r_i];

    always @(posedge clk) begin
        if (l_valid) rowL[l_x] <= l_data;
        if (r_valid) rowR[r_x] <= r_data;
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state <= 0; src_start <= 0; preload_done <= 0;
            out_valid <= 0; row_done <= 0;
            lc <= 0; rc <= 0; t <= 0; pc <= 0;
            t_r <= 0; y_r <= 0; p_valid <= 0;
            lq_r <= 0; rq_r <= 0; wq_r <= 0;
            out_data <= 0; out_x <= 0; out_y <= 0;
        end else begin
            src_start <= 0;
            preload_done <= 0;
            row_done <= 0;
            out_valid <= 0;
            case (state)
                2'd0: begin
                    if (preload) begin
                        src_start <= 1;
                        pc <= 0;
                        state <= 3;
                    end else if (run) begin
                        src_start <= 1;
                        lc <= 0; rc <= 0;
                        state <= 1;
                    end
                end
                2'd1: begin
                    if (l_valid) lc <= lc + 1;
                    if (r_valid) rc <= rc + 1;
                    if ((lc == W) && (rc == W)) begin
                        y_r <= y;
                        state <= 2;
                        t <= 0;
                    end
                end
                2'd2: begin
                    if (p_valid) begin
                        out_valid <= 1;
                        out_x <= t_r;
                        out_y <= y_r;
                        if (t_r < (W - OVERLAP)) begin
                            out_data <= lq_r;
                        end else if (t_r >= W) begin
                            out_data <= rq_r;
                        end else begin
                            c = t_r - (W - OVERLAP);
                            diff = $signed({1'b0, lq_r}) - $signed({1'b0, rq_r});
                            blend2 = ((diff * $signed({1'b0, wq_r}) + 48'sd32768) >>> 16)
                                     + $signed({1'b0, rq_r});
                            if (blend2 < 0)
                                out_data <= 16'd0;
                            else if (blend2 > 48'sd65535)
                                out_data <= 16'hFFFF;
                            else
                                out_data <= blend2[15:0];
                        end
                    end

                    if (t < WOUT) begin
                        lv = (t < W) ? rowL_q : 16'd0;
                        rv = (t >= (W - OVERLAP)) ? rowR_q : 16'd0;
                        lq_r <= lv;
                        rq_r <= rv;
                        c = (t >= (W - OVERLAP)) ? (t - (W - OVERLAP)) : 0;
                        wq_r <= ((t >= (W - OVERLAP)) && (t < W)) ? wgt[c] : 17'd0;
                        t_r <= t;
                        p_valid <= 1;
                        t <= t + 1;
                    end else begin
                        p_valid <= 0;
                        row_done <= 1;
                        state <= 0;
                    end
                end
                2'd3: begin
                    pc <= pc + 1;
                    if (pc == PRELOAD_CYCLES) begin
                        preload_done <= 1;
                        state <= 0;
                    end
                end
            endcase
        end
    end
endmodule
