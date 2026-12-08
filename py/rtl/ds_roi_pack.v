`timescale 1ns/1ps
// Stage 4c: ROI crop packager.
// Candidates found in frame N are latched, then the N_ROI ROI windows are
// captured from frame N+1 into a ping-pong buffer.  Readout emits an 8-word
// header followed by ROI_W*ROI_H pixels per ROI.  One frame of latency keeps
// the frame buffer out of the datapath (A7 has no spare full-frame BRAM).
//
// The port list is fixed at eight candidate/readout channels so downstream_top
// can expose a build-time N_ROI of 4 (original top-4 chain) or 8 (deployment
// default).  Channels >= N_ROI are never captured because cap_n is clamped to
// N_ROI, and their readout metadata/checksums stay zero.
module ds_roi_pack #(
    parameter integer DW = 480,
    parameter integer DH = 224,
    parameter integer ROI_W = 16,
    parameter integer ROI_H = 16,
    parameter integer N_ROI = 8
)(
    input  wire               clk,
    input  wire               rst_n,
    // half-resolution frame stream (from ds_downsample2)
    input  wire               in_valid,
    input  wire [15:0]        in_data,
    input  wire [8:0]         in_x,
    input  wire [7:0]         in_y,
    input  wire               in_frame_end,
    // candidates from the previous frame
    input  wire               cand_valid,
    input  wire [15:0]        cand_count,
    input  wire [8:0]         cand_x0,
    input  wire [8:0]         cand_x1,
    input  wire [8:0]         cand_x2,
    input  wire [8:0]         cand_x3,
    input  wire [8:0]         cand_x4,
    input  wire [8:0]         cand_x5,
    input  wire [8:0]         cand_x6,
    input  wire [8:0]         cand_x7,
    input  wire [7:0]         cand_y0,
    input  wire [7:0]         cand_y1,
    input  wire [7:0]         cand_y2,
    input  wire [7:0]         cand_y3,
    input  wire [7:0]         cand_y4,
    input  wire [7:0]         cand_y5,
    input  wire [7:0]         cand_y6,
    input  wire [7:0]         cand_y7,
    input  wire signed [26:0] cand_s0,
    input  wire signed [26:0] cand_s1,
    input  wire signed [26:0] cand_s2,
    input  wire signed [26:0] cand_s3,
    input  wire signed [26:0] cand_s4,
    input  wire signed [26:0] cand_s5,
    input  wire signed [26:0] cand_s6,
    input  wire signed [26:0] cand_s7,
    // packed stream: header words + pixels, one word per valid beat
    input  wire               pack_ready,
    output reg                pack_valid,
    output reg  [15:0]        pack_data,
    output reg                pack_sop,
    output reg                pack_eop,
    output reg  [2:0]         pack_idx,
    output reg                pack_done,
    // readout metadata and checksums (stable until the next capture ends)
    output reg  [15:0]        meta_frame_id,
    output reg  [15:0]        meta_count,
    output reg  [8:0]         meta_x0,
    output reg  [8:0]         meta_x1,
    output reg  [8:0]         meta_x2,
    output reg  [8:0]         meta_x3,
    output reg  [8:0]         meta_x4,
    output reg  [8:0]         meta_x5,
    output reg  [8:0]         meta_x6,
    output reg  [8:0]         meta_x7,
    output reg  [7:0]         meta_y0,
    output reg  [7:0]         meta_y1,
    output reg  [7:0]         meta_y2,
    output reg  [7:0]         meta_y3,
    output reg  [7:0]         meta_y4,
    output reg  [7:0]         meta_y5,
    output reg  [7:0]         meta_y6,
    output reg  [7:0]         meta_y7,
    output reg  signed [26:0] meta_s0,
    output reg  signed [26:0] meta_s1,
    output reg  signed [26:0] meta_s2,
    output reg  signed [26:0] meta_s3,
    output reg  signed [26:0] meta_s4,
    output reg  signed [26:0] meta_s5,
    output reg  signed [26:0] meta_s6,
    output reg  signed [26:0] meta_s7,
    output reg  [31:0]        chk0,
    output reg  [31:0]        chk1,
    output reg  [31:0]        chk2,
    output reg  [31:0]        chk3,
    output reg  [31:0]        chk4,
    output reg  [31:0]        chk5,
    output reg  [31:0]        chk6,
    output reg  [31:0]        chk7,
    output reg  [3:0]         packed_n,
    // 32-bit running sum over header+pixels (legacy name; not a polynomial CRC)
    output reg  [31:0]        pack_crc
);
    localparam integer DEPTH = ROI_W * ROI_H;
    localparam integer AW    = $clog2(DEPTH);
    localparam integer HEADER = 8;
    localparam integer TOTAL = HEADER + DEPTH;
    localparam integer WW    = $clog2(TOTAL);
    localparam integer CNW   = $clog2(N_ROI + 1);   // cap_n width
    localparam integer RIW   = (N_ROI > 1) ? $clog2(N_ROI) : 1;  // readout index
    localparam [CNW-1:0] N_ROI_C = N_ROI;

    localparam [1:0] ST_IDLE = 2'd0;
    localparam [1:0] ST_READ = 2'd1;
    localparam [1:0] ST_WAIT = 2'd2;

    // ---------------------------------------------------------------- capture
    reg [15:0] frame_id;
    reg        cap_active;
    reg        cap_pending;
    reg [CNW-1:0] cap_n;
    reg [15:0] cap_total;
    reg [15:0] cap_frame;
    reg [8:0]  cap_x [0:7];
    reg [7:0]  cap_y [0:7];
    reg signed [26:0] cap_s [0:7];
    reg        bank;

    function [8:0] clamp_x;
        input [8:0] cx;
        integer v;
        begin
            v = cx - (ROI_W / 2);
            if (v < 0) v = 0;
            if (v > (DW - ROI_W)) v = DW - ROI_W;
            clamp_x = v[8:0];
        end
    endfunction

    function [7:0] clamp_y;
        input [7:0] cy;
        integer v;
        begin
            v = cy - (ROI_H / 2);
            if (v < 0) v = 0;
            if (v > (DH - ROI_H)) v = DH - ROI_H;
            clamp_y = v[7:0];
        end
    endfunction

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) frame_id <= 16'd0;
        else if (in_frame_end) frame_id <= frame_id + 1'b1;
    end

    wire frame_start = in_valid && (in_x == 9'd0) && (in_y == 8'd0);
    // Include the frame-start beat combinationally so pixel (0,0) is written
    // with the same bank that the rest of the frame uses.
    wire cap_on = cap_active || (cap_pending && frame_start);

    wire in_roi0 = cap_on && in_valid && (cap_n >= 1) &&
                   (in_x >= cap_x[0]) && (in_x < cap_x[0] + ROI_W) &&
                   (in_y >= cap_y[0]) && (in_y < cap_y[0] + ROI_H);
    wire in_roi1 = cap_on && in_valid && (cap_n >= 2) &&
                   (in_x >= cap_x[1]) && (in_x < cap_x[1] + ROI_W) &&
                   (in_y >= cap_y[1]) && (in_y < cap_y[1] + ROI_H);
    wire in_roi2 = cap_on && in_valid && (cap_n >= 3) &&
                   (in_x >= cap_x[2]) && (in_x < cap_x[2] + ROI_W) &&
                   (in_y >= cap_y[2]) && (in_y < cap_y[2] + ROI_H);
    wire in_roi3 = cap_on && in_valid && (cap_n >= 4) &&
                   (in_x >= cap_x[3]) && (in_x < cap_x[3] + ROI_W) &&
                   (in_y >= cap_y[3]) && (in_y < cap_y[3] + ROI_H);
    wire in_roi4 = cap_on && in_valid && (cap_n >= 5) &&
                   (in_x >= cap_x[4]) && (in_x < cap_x[4] + ROI_W) &&
                   (in_y >= cap_y[4]) && (in_y < cap_y[4] + ROI_H);
    wire in_roi5 = cap_on && in_valid && (cap_n >= 6) &&
                   (in_x >= cap_x[5]) && (in_x < cap_x[5] + ROI_W) &&
                   (in_y >= cap_y[5]) && (in_y < cap_y[5] + ROI_H);
    wire in_roi6 = cap_on && in_valid && (cap_n >= 7) &&
                   (in_x >= cap_x[6]) && (in_x < cap_x[6] + ROI_W) &&
                   (in_y >= cap_y[6]) && (in_y < cap_y[6] + ROI_H);
    wire in_roi7 = cap_on && in_valid && (cap_n >= 8) &&
                   (in_x >= cap_x[7]) && (in_x < cap_x[7] + ROI_W) &&
                   (in_y >= cap_y[7]) && (in_y < cap_y[7] + ROI_H);

    wire [AW-1:0] loc0 = (in_y - cap_y[0]) * ROI_W + (in_x - cap_x[0]);
    wire [AW-1:0] loc1 = (in_y - cap_y[1]) * ROI_W + (in_x - cap_x[1]);
    wire [AW-1:0] loc2 = (in_y - cap_y[2]) * ROI_W + (in_x - cap_x[2]);
    wire [AW-1:0] loc3 = (in_y - cap_y[3]) * ROI_W + (in_x - cap_x[3]);
    wire [AW-1:0] loc4 = (in_y - cap_y[4]) * ROI_W + (in_x - cap_x[4]);
    wire [AW-1:0] loc5 = (in_y - cap_y[5]) * ROI_W + (in_x - cap_x[5]);
    wire [AW-1:0] loc6 = (in_y - cap_y[6]) * ROI_W + (in_x - cap_x[6]);
    wire [AW-1:0] loc7 = (in_y - cap_y[7]) * ROI_W + (in_x - cap_x[7]);

    (* ram_style = "distributed" *) reg [15:0] buf0 [0:2*DEPTH-1];
    (* ram_style = "distributed" *) reg [15:0] buf1 [0:2*DEPTH-1];
    (* ram_style = "distributed" *) reg [15:0] buf2 [0:2*DEPTH-1];
    (* ram_style = "distributed" *) reg [15:0] buf3 [0:2*DEPTH-1];
    (* ram_style = "distributed" *) reg [15:0] buf4 [0:2*DEPTH-1];
    (* ram_style = "distributed" *) reg [15:0] buf5 [0:2*DEPTH-1];
    (* ram_style = "distributed" *) reg [15:0] buf6 [0:2*DEPTH-1];
    (* ram_style = "distributed" *) reg [15:0] buf7 [0:2*DEPTH-1];

    // Reset-free write ports; 8 ping-pong banks map to LUTRAM (Vivado rejects
    // block RAM for this read/write split on A7).
    always @(posedge clk) begin
        if (in_roi0) buf0[{bank, loc0}] <= in_data;
        if (in_roi1) buf1[{bank, loc1}] <= in_data;
        if (in_roi2) buf2[{bank, loc2}] <= in_data;
        if (in_roi3) buf3[{bank, loc3}] <= in_data;
        if (in_roi4) buf4[{bank, loc4}] <= in_data;
        if (in_roi5) buf5[{bank, loc5}] <= in_data;
        if (in_roi6) buf6[{bank, loc6}] <= in_data;
        if (in_roi7) buf7[{bank, loc7}] <= in_data;
    end

    // Capture checksums; clear at candidate load, accumulate on each write.
    reg [31:0] chk_run [0:7];
    integer    ki;
    integer    mi;
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            for (ki = 0; ki < 8; ki = ki + 1)
                chk_run[ki] <= 32'd0;
        end else if (cand_valid) begin
            for (ki = 0; ki < 8; ki = ki + 1)
                chk_run[ki] <= 32'd0;
        end else begin
            if (in_roi0) chk_run[0] <= chk_run[0] + in_data;
            if (in_roi1) chk_run[1] <= chk_run[1] + in_data;
            if (in_roi2) chk_run[2] <= chk_run[2] + in_data;
            if (in_roi3) chk_run[3] <= chk_run[3] + in_data;
            if (in_roi4) chk_run[4] <= chk_run[4] + in_data;
            if (in_roi5) chk_run[5] <= chk_run[5] + in_data;
            if (in_roi6) chk_run[6] <= chk_run[6] + in_data;
            if (in_roi7) chk_run[7] <= chk_run[7] + in_data;
        end
    end

    // ---------------------------------------------------------------- readout
    reg [1:0]  state;
    reg [RIW-1:0] rd_i;
    reg [WW-1:0] rd_word;
    reg [AW-1:0] rd_addr;
    reg        rd_bank;
    reg [15:0] rd_data;

    // The buffer read is synchronous; rd_data is consumed one cycle later.
    always @(posedge clk) begin
        case (rd_i)
            3'd0: rd_data <= buf0[{rd_bank, rd_addr}];
            3'd1: rd_data <= buf1[{rd_bank, rd_addr}];
            3'd2: rd_data <= buf2[{rd_bank, rd_addr}];
            3'd3: rd_data <= buf3[{rd_bank, rd_addr}];
            3'd4: rd_data <= buf4[{rd_bank, rd_addr}];
            3'd5: rd_data <= buf5[{rd_bank, rd_addr}];
            3'd6: rd_data <= buf6[{rd_bank, rd_addr}];
            default: rd_data <= buf7[{rd_bank, rd_addr}];
        endcase
    end

    reg [8:0] sel_x;
    reg [7:0] sel_y;
    reg signed [26:0] sel_s;
    always @* begin
        case (rd_i)
            3'd0: begin sel_x = meta_x0; sel_y = meta_y0; sel_s = meta_s0; end
            3'd1: begin sel_x = meta_x1; sel_y = meta_y1; sel_s = meta_s1; end
            3'd2: begin sel_x = meta_x2; sel_y = meta_y2; sel_s = meta_s2; end
            3'd3: begin sel_x = meta_x3; sel_y = meta_y3; sel_s = meta_s3; end
            3'd4: begin sel_x = meta_x4; sel_y = meta_y4; sel_s = meta_s4; end
            3'd5: begin sel_x = meta_x5; sel_y = meta_y5; sel_s = meta_s5; end
            3'd6: begin sel_x = meta_x6; sel_y = meta_y6; sel_s = meta_s6; end
            default: begin sel_x = meta_x7; sel_y = meta_y7; sel_s = meta_s7; end
        endcase
    end

    wire [15:0] hdr_word =
        (rd_word == 0)  ? 16'hA55A :
        (rd_word == 1)  ? {7'd0, sel_x} :
        (rd_word == 2)  ? {8'd0, sel_y} :
        (rd_word == 3)  ? sel_s[15:0] :
        (rd_word == 4)  ? {5'd0, sel_s[26:16]} :
        (rd_word == 5)  ? meta_frame_id :
        (rd_word == 6)  ? {13'd0, rd_i} :
                          16'h5AA5;

    wire cap_end = cap_active && in_frame_end;
    wire last_pixel = (rd_i == packed_n[RIW-1:0] - 1'b1);

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state <= ST_IDLE;
            cap_active <= 1'b0;
            cap_pending <= 1'b0;
            cap_n <= {CNW{1'b0}}; cap_total <= 16'd0; cap_frame <= 16'd0;
            for (mi = 0; mi < 8; mi = mi + 1) begin
                cap_x[mi] <= 9'd0;
                cap_y[mi] <= 8'd0;
                cap_s[mi] <= 27'sd0;
            end
            bank <= 1'b0;
            rd_i <= {RIW{1'b0}}; rd_word <= {WW{1'b0}}; rd_addr <= {AW{1'b0}};
            rd_bank <= 1'b0;
            pack_valid <= 1'b0; pack_data <= 16'd0;
            pack_sop <= 1'b0; pack_eop <= 1'b0;
            pack_idx <= 3'd0; pack_done <= 1'b0;
            meta_frame_id <= 16'd0; meta_count <= 16'd0;
            meta_x0 <= 9'd0; meta_x1 <= 9'd0; meta_x2 <= 9'd0; meta_x3 <= 9'd0;
            meta_x4 <= 9'd0; meta_x5 <= 9'd0; meta_x6 <= 9'd0; meta_x7 <= 9'd0;
            meta_y0 <= 8'd0; meta_y1 <= 8'd0; meta_y2 <= 8'd0; meta_y3 <= 8'd0;
            meta_y4 <= 8'd0; meta_y5 <= 8'd0; meta_y6 <= 8'd0; meta_y7 <= 8'd0;
            meta_s0 <= 27'sd0; meta_s1 <= 27'sd0;
            meta_s2 <= 27'sd0; meta_s3 <= 27'sd0;
            meta_s4 <= 27'sd0; meta_s5 <= 27'sd0;
            meta_s6 <= 27'sd0; meta_s7 <= 27'sd0;
            chk0 <= 32'd0; chk1 <= 32'd0; chk2 <= 32'd0; chk3 <= 32'd0;
            chk4 <= 32'd0; chk5 <= 32'd0; chk6 <= 32'd0; chk7 <= 32'd0;
            packed_n <= 4'd0;
            pack_crc <= 32'd0;
        end else begin
            pack_valid <= 1'b0;
            pack_sop <= 1'b0;
            pack_eop <= 1'b0;
            pack_done <= 1'b0;

            if (cand_valid) begin
                cap_pending <= 1'b1;
                cap_n <= (cand_count > N_ROI) ? N_ROI_C : cand_count[CNW-1:0];
                cap_total <= cand_count;
                cap_x[0] <= clamp_x(cand_x0);
                cap_x[1] <= clamp_x(cand_x1);
                cap_x[2] <= clamp_x(cand_x2);
                cap_x[3] <= clamp_x(cand_x3);
                cap_x[4] <= clamp_x(cand_x4);
                cap_x[5] <= clamp_x(cand_x5);
                cap_x[6] <= clamp_x(cand_x6);
                cap_x[7] <= clamp_x(cand_x7);
                cap_y[0] <= clamp_y(cand_y0);
                cap_y[1] <= clamp_y(cand_y1);
                cap_y[2] <= clamp_y(cand_y2);
                cap_y[3] <= clamp_y(cand_y3);
                cap_y[4] <= clamp_y(cand_y4);
                cap_y[5] <= clamp_y(cand_y5);
                cap_y[6] <= clamp_y(cand_y6);
                cap_y[7] <= clamp_y(cand_y7);
                cap_s[0] <= cand_s0; cap_s[1] <= cand_s1;
                cap_s[2] <= cand_s2; cap_s[3] <= cand_s3;
                cap_s[4] <= cand_s4; cap_s[5] <= cand_s5;
                cap_s[6] <= cand_s6; cap_s[7] <= cand_s7;
                bank <= ~bank;
            end

            // Start on the next frame boundary, never mid-frame: if the
            // candidate pulse arrives after the next frame's first pixel,
            // the window is taken from the frame after that instead.
            if (cap_pending && frame_start) begin
                cap_pending <= 1'b0;
                cap_active <= 1'b1;
                cap_frame <= frame_id;
            end

            if (cap_end) begin
                cap_active <= 1'b0;
                meta_frame_id <= cap_frame;
                meta_count <= cap_total;
                meta_x0 <= cap_x[0]; meta_x1 <= cap_x[1];
                meta_x2 <= cap_x[2]; meta_x3 <= cap_x[3];
                meta_x4 <= cap_x[4]; meta_x5 <= cap_x[5];
                meta_x6 <= cap_x[6]; meta_x7 <= cap_x[7];
                meta_y0 <= cap_y[0]; meta_y1 <= cap_y[1];
                meta_y2 <= cap_y[2]; meta_y3 <= cap_y[3];
                meta_y4 <= cap_y[4]; meta_y5 <= cap_y[5];
                meta_y6 <= cap_y[6]; meta_y7 <= cap_y[7];
                meta_s0 <= cap_s[0]; meta_s1 <= cap_s[1];
                meta_s2 <= cap_s[2]; meta_s3 <= cap_s[3];
                meta_s4 <= cap_s[4]; meta_s5 <= cap_s[5];
                meta_s6 <= cap_s[6]; meta_s7 <= cap_s[7];
                packed_n <= cap_n;
                pack_crc <= 32'd0;
                // Include the frame-end pixel in the checksum latch.
                chk0 <= chk_run[0] + (in_roi0 ? {16'd0, in_data} : 32'd0);
                chk1 <= chk_run[1] + (in_roi1 ? {16'd0, in_data} : 32'd0);
                chk2 <= chk_run[2] + (in_roi2 ? {16'd0, in_data} : 32'd0);
                chk3 <= chk_run[3] + (in_roi3 ? {16'd0, in_data} : 32'd0);
                chk4 <= chk_run[4] + (in_roi4 ? {16'd0, in_data} : 32'd0);
                chk5 <= chk_run[5] + (in_roi5 ? {16'd0, in_data} : 32'd0);
                chk6 <= chk_run[6] + (in_roi6 ? {16'd0, in_data} : 32'd0);
                chk7 <= chk_run[7] + (in_roi7 ? {16'd0, in_data} : 32'd0);
                if (cap_n == {CNW{1'b0}}) begin
                    pack_done <= 1'b1;
                end else begin
                    state <= ST_READ;
                    rd_i <= {RIW{1'b0}};
                    rd_word <= {WW{1'b0}};
                    rd_addr <= {AW{1'b0}};
                    rd_bank <= bank;
                end
            end

            case (state)
                ST_IDLE: ;
                ST_READ: begin
                    if (pack_ready) begin
                        if (rd_word < HEADER) begin
                            pack_valid <= 1'b1;
                            pack_data <= hdr_word;
                            pack_crc <= pack_crc + hdr_word;
                            pack_sop <= (rd_word == 0);
                            pack_idx <= rd_i;
                            if (rd_word == HEADER - 1) begin
                                rd_addr <= {AW{1'b0}};
                                state <= ST_WAIT;
                            end else begin
                                rd_word <= rd_word + 1'b1;
                            end
                        end else begin
                            pack_valid <= 1'b1;
                            pack_data <= rd_data;
                            pack_crc <= pack_crc + rd_data;
                            pack_idx <= rd_i;
                            if (rd_word == TOTAL - 1) begin
                                pack_eop <= 1'b1;
                                if (last_pixel) begin
                                    pack_done <= 1'b1;
                                    state <= ST_IDLE;
                                end else begin
                                    rd_i <= rd_i + 1'b1;
                                    rd_word <= {WW{1'b0}};
                                end
                            end else begin
                                rd_addr <= rd_addr + 1'b1;
                                rd_word <= rd_word + 1'b1;
                            end
                        end
                    end
                end
                ST_WAIT: begin
                    // Address 0 was presented during this cycle (rd_addr=0),
                    // so rd_data now holds pixel 0.  Address 1 is presented
                    // during the first pixel cycle to keep the read pipe full.
                    rd_addr <= {{(AW-1){1'b0}}, 1'b1};
                    rd_word <= HEADER;
                    state <= ST_READ;
                end
                default: state <= ST_IDLE;
            endcase
        end
    end
endmodule
