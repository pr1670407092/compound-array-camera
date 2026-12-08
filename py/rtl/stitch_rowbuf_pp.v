`timescale 1ns/1ps
// Ping-pong row buffers for a streaming 2-lane front end.
// Input rows may arrive while the previous row is being output.
// No backpressure: the input row period must exceed WOUT+2 clocks
// (962 for W=512/OVERLAP=64), otherwise rows can be overwritten.
//
// Resolution parameters (defaults keep the 512x256 demo bit-identical):
//   H selects the row counter width; XW/YW/OXW/TW/CW/IW derive from W/H/OVERLAP.
module stitch_rowbuf_pp #(
    parameter integer W = 512,
    parameter integer H = 256,
    parameter integer OVERLAP = 64,
    parameter integer EDGE_REPLICATE = 0,  // 1: BPC dropped the last column
    parameter integer XW = $clog2(W) + 1,
    parameter integer YW = $clog2(H) + 1,
    parameter integer OXW = $clog2(2 * W - OVERLAP),
    // WOUT+1 deep so a power-of-two WOUT cannot wrap the t counter.
    parameter integer TW = $clog2(2 * W - OVERLAP + 1),
    parameter integer CW = $clog2(W) + 1,
    parameter integer IW = $clog2(W),
    parameter         WGT_FILE = "feather_w.mem"
)(
    input  wire        clk,
    input  wire        rst_n,
    input  wire        run,
    input  wire [YW-1:0] y,
    input  wire        l_valid,
    input  wire [15:0] l_data,
    input  wire [XW-1:0] l_x,
    input  wire        r_valid,
    input  wire [15:0] r_data,
    input  wire [XW-1:0] r_x,
    output reg         out_valid,
    output reg  [15:0] out_data,
    output reg  [OXW-1:0] out_x,
    output reg  [YW-1:0] out_y,
    output reg         row_done
);
    localparam integer WOUT = 2 * W - OVERLAP;

    (* ram_style = "distributed" *) reg [15:0] rowL0 [0:W-1];
    (* ram_style = "distributed" *) reg [15:0] rowL1 [0:W-1];
    (* ram_style = "distributed" *) reg [15:0] rowR0 [0:W-1];
    (* ram_style = "distributed" *) reg [15:0] rowR1 [0:W-1];
    reg [16:0] wgt [0:OVERLAP-1];
    initial $readmemh(WGT_FILE, wgt);

    reg        wr_bank;
    reg        full_bank;
    reg        rd_bank;
    reg        ready;
    reg        row_marked;
    reg [YW-1:0] row_y0, row_y1;
    reg [CW-1:0] row_count;
    reg [1:0]  state;
    reg [TW-1:0] t;
    reg [TW-1:0] t_r;
    reg [YW-1:0] y_r;
    reg        p_valid;
    reg [15:0] lq_r, rq_r, lv, rv;
    reg [16:0] wq_r;
    reg signed [17:0] diff;
    reg signed [47:0] blend2;

    // BPC's 3x3 window drops the last source column, so the 512th slot is
    // not written. Read the previous column instead of creating a second
    // write port (a second write would stop RAM inference).
    wire [IW-1:0] l_i = (t < W) ? ((EDGE_REPLICATE && (t == W - 1)) ? (W - 2) : t) : {IW{1'b0}};
    wire [IW-1:0] r_i = (t >= (W - OVERLAP)) ?
                      ((EDGE_REPLICATE && (t == WOUT - 1)) ? (W - 2) : (t - (W - OVERLAP))) : {IW{1'b0}};
    wire [15:0] rowL_q = wr_bank ? rowL1[l_i] : rowL0[l_i]; // replaced below at output
    wire [15:0] rowR_q = wr_bank ? rowR1[r_i] : rowR0[r_i];

    // Output bank selection (full_bank), not the write bank.
    wire [15:0] outL_q = rd_bank ? rowL1[l_i] : rowL0[l_i];
    wire [15:0] outR_q = rd_bank ? rowR1[r_i] : rowR0[r_i];



    // The bank toggles on the first pixel of a new row; that pixel must go to
    // the new bank, not the one being retired.
    wire wr_bank_eff = (l_valid && (l_x == 0) && (row_count != 0)) ? ~wr_bank : wr_bank;

    always @(posedge clk) begin
        if (run && l_valid) begin
            if (wr_bank_eff) rowL1[l_x] <= l_data;
            else             rowL0[l_x] <= l_data;
        end
        if (run && r_valid) begin
            if (wr_bank_eff) rowR1[r_x] <= r_data;
            else             rowR0[r_x] <= r_data;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            wr_bank <= 0; full_bank <= 0; rd_bank <= 0; ready <= 0; row_count <= 0;
            row_marked <= 0;
            row_y0 <= 0; row_y1 <= 0;
            out_valid <= 0; out_data <= 0; out_x <= 0; out_y <= 0; row_done <= 0;
            state <= 0; t <= 0; t_r <= 0; y_r <= 0; p_valid <= 0;
            lq_r <= 0; rq_r <= 0; wq_r <= 0;
        end else if (!run) begin
            state <= 0; out_valid <= 0; row_done <= 0; t <= 0; ready <= 0;
            p_valid <= 0; t_r <= 0; lq_r <= 0; rq_r <= 0; wq_r <= 0;
            row_marked <= 0; row_count <= 0; full_bank <= 0;
            wr_bank <= 0; rd_bank <= 0; row_y0 <= 0; row_y1 <= 0;
        end else begin
            out_valid <= 0;
            row_done <= 0;

            // Input side: toggle write bank at each row start and mark complete.
            if (l_valid && (l_x == 0)) begin
                if (row_count != 0) wr_bank <= ~wr_bank;
                row_count <= 1;
                row_marked <= 0;
            end else if (l_valid && row_count != 0) begin
                row_count <= row_count + 1;
            end
            if (l_valid && (l_x >= W - 2) && !row_marked) begin
                full_bank <= wr_bank;
                ready <= 1;
                row_marked <= 1;
                if (wr_bank) row_y1 <= y; else row_y0 <= y;
            end

            case (state)
                0: if (ready) begin
                    ready <= 0;
                    rd_bank <= full_bank;
                    t <= 0;
                    if (full_bank) y_r <= row_y1; else y_r <= row_y0;
                    state <= 1;
                end
                1: begin
                    if (t < WOUT) begin
                        lv = (t < W) ? outL_q : 16'd0;
                        rv = (t >= (W - OVERLAP)) ? outR_q : 16'd0;
                        lq_r <= lv;
                        rq_r <= rv;
                        wq_r <= ((t >= (W - OVERLAP)) && (t < W)) ? wgt[t - (W - OVERLAP)] : 17'd0;
                        t_r <= t;
                        p_valid <= 1;
                        t <= t + 1;
                    end else begin
                        p_valid <= 0;
                        row_done <= 1;
                        state <= 0;
                    end
                    if (p_valid) begin
                        out_valid <= 1;
                        out_x <= t_r;
                        out_y <= y_r;
                        if (t_r < (W - OVERLAP)) out_data <= lq_r;
                        else if (t_r >= W) out_data <= rq_r;
                        else begin
                            diff = $signed({1'b0, lq_r}) - $signed({1'b0, rq_r});
                            blend2 = ((diff * $signed({1'b0, wq_r}) + 48'sd32768) >>> 16)
                                     + $signed({1'b0, rq_r});
                            if (blend2 < 0) out_data <= 16'd0;
                            else if (blend2 > 48'sd65535) out_data <= 16'hFFFF;
                            else out_data <= blend2[15:0];
                        end
                    end
                end
            endcase
        end
    end
endmodule
