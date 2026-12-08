`timescale 1ns/1ps
// Stage 4b: 8-connected component labeling on the thresholded matched-filter
// map.  Horizontal runs are queued at pixel rate; the merge engine compares
// each run with the previous row's runs, merges provisional labels through a
// union-find table, and accumulates per-root statistics (bbox, area, peak,
// weighted-centroid sums) live.  At frame end only the roots have to be
// scanned; the N_ROI strongest components are emitted as ROI candidates
// (deployment default N_ROI=8; N_ROI=4 reproduces the original top-4 chain).
//
// Stats and the label table are double-banked: the resolver for frame N reads
// one bank while frame N+1 scans into the other.  That keeps the frame-end
// work off the pixel path even when frames are back-to-back on the board.
module ds_ccl #(
    parameter integer W = 480,
    parameter integer H = 224,
    parameter integer MAX_RUNS = 256,
    parameter integer MAX_LABELS = 256,
    parameter integer FIFO_DEPTH = 512,
    parameter signed [26:0] THRESH = 27'sd450,
    parameter integer N_ROI = 8
)(
    input  wire               clk,
    input  wire               rst_n,
    input  wire               in_valid,
    input  wire signed [26:0] in_score,
    input  wire [8:0]         in_x,
    input  wire [7:0]         in_y,
    // One pulse when the frame has been resolved.  out_c* stay stable until
    // the next pulse.
    output reg                out_valid,
    output reg  [15:0]        out_count,
    // {cy[11:0], cx[12:0], area[17:0], ymax[7:0], ymin[7:0],
    //  xmax[8:0], xmin[8:0], peak[26:0]}
    // cx/cy are Q4 weighted centroids in CCL input coordinates: value/16 is
    // the subpixel centre.  The extra four fractional bits keep the centroid
    // error below 1/32 px instead of the +-0.5 px of integer rounding, which
    // matters because the L3 match radius is only 1 half-res pixel.
    output reg  [103:0]       out_c0,
    output reg  [103:0]       out_c1,
    output reg  [103:0]       out_c2,
    output reg  [103:0]       out_c3,
    output reg  [103:0]       out_c4,
    output reg  [103:0]       out_c5,
    output reg  [103:0]       out_c6,
    output reg  [103:0]       out_c7,
    output reg                out_overflow
);
    localparam integer RUN_AW  = $clog2(MAX_RUNS);
    localparam integer LAB_W   = $clog2(MAX_LABELS);
    localparam integer LAB_CW  = LAB_W + 1;
    localparam integer FIFO_AW = $clog2(FIFO_DEPTH);
    localparam integer EV_DEPTH = 8;
    localparam integer SW_W = 44;   // sum of score-THRESH over a component
    localparam integer SX_W = 54;   // sum of x*(score-THRESH)
    localparam integer SY_W = 54;   // sum of y*(score-THRESH)
    localparam integer STAT_W = 79 + SW_W + SX_W + SY_W;  // 231
    localparam integer FIFO_W = 55 + SW_W + SX_W + SY_W;  // 207

    // Run FIFO entry: {fid[1:0], y[7:0], peak[26:0], end[8:0], start[8:0]}
    localparam integer FE_FID_HI = 54;

    // Stats record: {sw[43:0], sx[53:0], sy[53:0],
    //                 peak[26:0], xmin[8:0], xmax[8:0], ymin[7:0],
    //                 ymax[7:0], area[17:0]}
    // The legacy 79-bit bbox/area/peak record stays in bits [78:0] so the
    // existing merge/pack field offsets remain valid.
    function [STAT_W-1:0] stat_run;
        input signed [26:0] peak;
        input [8:0] xs;
        input [8:0] xe;
        input [7:0] yy;
        input [17:0] len;
        input [SW_W-1:0] sw;
        input [SX_W-1:0] sx;
        input [SY_W-1:0] sy;
        begin
            stat_run = {sw, sx, sy, peak, xs, xe, yy, yy, len};
        end
    endfunction

    function [STAT_W-1:0] stat_merge;
        input [STAT_W-1:0] a;
        input [STAT_W-1:0] b;
        reg signed [26:0] ap, bp;
        reg [8:0] ax0, ax1, bx0, bx1;
        reg [7:0] ay0, ay1, by0, by1;
        reg [17:0] aa, ba;
        reg [SW_W-1:0] asw, bsw;
        reg [SX_W-1:0] asx, bsx;
        reg [SY_W-1:0] asy, bsy;
        begin
            ap = a[78:52]; bp = b[78:52];
            ax0 = a[51:43]; ax1 = a[42:34];
            bx0 = b[51:43]; bx1 = b[42:34];
            ay0 = a[33:26]; ay1 = a[25:18];
            by0 = b[33:26]; by1 = b[25:18];
            aa = a[17:0]; ba = b[17:0];
            asw = a[230:187]; bsw = b[230:187];
            asx = a[186:133]; bsx = b[186:133];
            asy = a[132:79];  bsy = b[132:79];
            stat_merge = {
                asw + bsw, asx + bsx, asy + bsy,
                (ap > bp) ? ap : bp,
                (ax0 < bx0) ? ax0 : bx0,
                (ax1 > bx1) ? ax1 : bx1,
                (ay0 < by0) ? ay0 : by0,
                (ay1 > by1) ? ay1 : by1,
                aa + ba
            };
        end
    endfunction

    // ------------------------------------------------------------ run detector
    reg               run_active;
    reg [8:0]         run_start;
    reg signed [26:0] run_peak;
    reg [SW_W-1:0]    run_sw;
    reg [SX_W-1:0]    run_sx;
    reg [1:0]         frame_fid;
    reg               det_overflow;

    wire bin = (in_score > THRESH);
    wire signed [26:0] weight = in_score - THRESH;
    wire [SW_W-1:0] weight_sw = {{(SW_W-27){1'b0}}, weight};
    wire [35:0] xw_prod = in_x * weight;
    wire [SX_W-1:0] xw_sx = {{(SX_W-36){1'b0}}, xw_prod};
    wire [SW_W-1:0] add_sw = bin ? weight_sw : {SW_W{1'b0}};
    wire [SX_W-1:0] add_sx = bin ? xw_sx : {SX_W{1'b0}};
    wire [SW_W-1:0] push_sw = run_active ? (run_sw + add_sw) : add_sw;
    wire [SX_W-1:0] push_sx = run_active ? (run_sx + add_sx) : add_sx;
    wire [51:0] push_sy_prod = in_y * push_sw;
    wire [SY_W-1:0] push_sy = {{(SY_W-52){1'b0}}, push_sy_prod};
    wire [8:0] det_start = run_active ? run_start : in_x;
    wire [8:0] det_end   = bin ? (W - 1) : (in_x - 9'd1);
    wire signed [26:0] det_peak =
        (run_active && (run_peak > in_score)) ? run_peak : in_score;
    wire run_push = in_valid &&
                    ((bin && (in_x == W - 1)) || (!bin && run_active));
    wire frame_pixel_end = in_valid && (in_x == W - 1);
    wire frame_end = frame_pixel_end && (in_y == H - 1);

    // --------------------------------------------------------------- run FIFO
    // FWFT queue: occupancy counter plus a registered head word.  The read
    // pointer only addresses the RAM, never the empty/full compare, so
    // synthesis cannot fold it to a constant.
    localparam integer FIFO_CW = $clog2(FIFO_DEPTH + 1);
    (* ram_style = "distributed" *) reg [FIFO_W-1:0] fifo_mem [0:FIFO_DEPTH-1];
    reg [FIFO_AW-1:0] fifo_wr, fifo_rd;
    reg [FIFO_CW-1:0] fifo_count;
    reg [FIFO_W-1:0]        fifo_head_q;
    wire fifo_empty = (fifo_count == 0);
    wire fifo_full  = (fifo_count == FIFO_DEPTH);
    wire [8:0]  head_start = fifo_head_q[8:0];
    wire [8:0]  head_end   = fifo_head_q[17:9];
    wire signed [26:0] head_peak = fifo_head_q[44:18];
    wire [7:0]  head_y   = fifo_head_q[52:45];
    wire [1:0]  head_fid = fifo_head_q[FE_FID_HI:53];
    wire [SY_W-1:0] head_sy = fifo_head_q[108:55];
    wire [SX_W-1:0] head_sx = fifo_head_q[162:109];
    wire [SW_W-1:0] head_sw = fifo_head_q[206:163];

    // Frame events: one entry per frame, kept out of the run FIFO so a full
    // run queue can never swallow a row/frame boundary.
    reg [2:0] ev_mem [0:EV_DEPTH-1];
    reg [3:0] ev_count;
    wire ev_empty = (ev_count == 0);
    wire ev_full  = (ev_count == EV_DEPTH);
    wire [2:0] ev_head = ev_mem[0];
    wire [1:0] ev_head_fid = ev_head[2:1];
    wire       ev_head_ov  = ev_head[0];

    wire ev_ov = det_overflow | (run_push && fifo_full) | ev_full;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            run_active <= 1'b0;
            run_start <= 9'd0;
            run_peak <= 27'sd0;
            run_sw <= {SW_W{1'b0}};
            run_sx <= {SX_W{1'b0}};
            frame_fid <= 2'd0;
            det_overflow <= 1'b0;
        end else begin
            if (in_valid) begin
                // A new frame can only begin after the previous frame's last
                // pixel was finalized, so run_active is expected to be 0 here.
                if ((in_x == 9'd0) && (in_y == 8'd0))
                    run_active <= 1'b0;

                if (bin) begin
                    if (!run_active) begin
                        run_active <= 1'b1;
                        run_start <= in_x;
                        run_peak <= in_score;
                        run_sw <= weight_sw;
                        run_sx <= xw_sx;
                    end else begin
                        if (in_score > run_peak)
                            run_peak <= in_score;
                        run_sw <= run_sw + weight_sw;
                        run_sx <= run_sx + xw_sx;
                    end
                    if (in_x == W - 1)
                        run_active <= 1'b0;
                end else if (run_active) begin
                    run_active <= 1'b0;
                end

                if (run_push && fifo_full)
                    det_overflow <= 1'b1;

                if (frame_end) begin
                    if (ev_full)
                        det_overflow <= 1'b1;
                    frame_fid <= frame_fid + 1'b1;
                    det_overflow <= 1'b0;
                end
            end
        end
    end

    // Memory arrays stay out of the reset branch: resets on a RAM array stop
    // Vivado from inferring distributed RAM and dissolve it into registers.
    wire [FIFO_W-1:0] fifo_wdata =
        {push_sw, push_sx, push_sy, frame_fid, in_y, det_peak, det_end, det_start};
    wire fifo_push = in_valid && run_push && !fifo_full;
    always @(posedge clk) begin
        if (fifo_push)
            fifo_mem[fifo_wr] <= fifo_wdata;
    end

    wire ev_push = in_valid && frame_end && !ev_full;

    // ------------------------------------------------------- label / stats RAM
    // Two banks.  The scanner uses scan_bank; the resolver captures res_bank.
    (* ram_style = "distributed" *) reg [LAB_W-1:0] parent0 [0:MAX_LABELS-1];
    (* ram_style = "distributed" *) reg [LAB_W-1:0] parent1 [0:MAX_LABELS-1];
    (* ram_style = "distributed" *) reg [3:0]       rank0   [0:MAX_LABELS-1];
    (* ram_style = "distributed" *) reg [3:0]       rank1   [0:MAX_LABELS-1];
    (* ram_style = "distributed" *) reg [STAT_W-1:0] stats0  [0:MAX_LABELS-1];
    (* ram_style = "distributed" *) reg [STAT_W-1:0] stats1  [0:MAX_LABELS-1];

    // Previous/current row run lists.  Each entry is {end, start, label}
    // packed as {start[8:0], end[8:0], label}.
    (* ram_style = "distributed" *) reg [26:0] runs0 [0:MAX_RUNS-1];
    (* ram_style = "distributed" *) reg [26:0] runs1 [0:MAX_RUNS-1];

    reg scan_bank, prev_bank, cur_bank;

    reg [RUN_AW-1:0] prev_count, cur_count, scan_ptr, prev_addr;

    wire [26:0] prev_dout = prev_bank ? runs1[prev_addr] : runs0[prev_addr];
    wire [8:0]  pv_start = prev_dout[8:0];
    wire [8:0]  pv_end   = prev_dout[17:9];
    wire [LAB_W-1:0] pv_label = prev_dout[17+LAB_W:18];

    // -------------------------------------------------------- merge engine FSM
    localparam [4:0] S_WAIT      = 5'd0;
    localparam [4:0] S_ROW       = 5'd1;
    localparam [4:0] S_ADV       = 5'd2;
    localparam [4:0] S_SCAN      = 5'd3;
    localparam [4:0] S_FIND      = 5'd4;
    localparam [4:0] S_UFIND_B   = 5'd5;
    localparam [4:0] S_ULINK_A   = 5'd6;
    localparam [4:0] S_ULINK_B   = 5'd7;
    localparam [4:0] S_ULINK_C   = 5'd8;
    localparam [4:0] S_USTAT_A   = 5'd9;
    localparam [4:0] S_USTAT_B   = 5'd10;
    localparam [4:0] S_USTAT_W   = 5'd11;
    localparam [4:0] S_FIND_ROOT = 5'd12;
    localparam [4:0] S_STAT_RD   = 5'd13;
    localparam [4:0] S_STAT_WR   = 5'd14;
    localparam [4:0] S_ALLOC     = 5'd15;
    localparam [4:0] S_WRITE     = 5'd16;
    localparam [4:0] S_FINAL     = 5'd17;

    reg [4:0]  state;
    reg [8:0]  cur_start, cur_end;
    reg signed [26:0] cur_peak;
    reg [7:0]  cur_y, cur_row;
    reg [SW_W-1:0] cur_sw;
    reg [SX_W-1:0] cur_sx;
    reg [SY_W-1:0] cur_sy;
    reg [1:0]  cur_fid;

    reg [LAB_W-1:0] chosen;
    reg             chosen_valid;
    reg [LAB_W-1:0] find_ptr, find_root;
    reg [3:0]       find_depth;
    reg [4:0]       find_ret;
    reg [LAB_W-1:0] union_other, root_a, root_b;
    reg [LAB_W-1:0] hi_root, lo_root;
    reg [3:0]       rank_a, rank_b;
    reg [STAT_W-1:0] stat_a, stat_b;
    reg [LAB_W-1:0] label_for_run;
    reg [LAB_W-1:0] label_count;
    reg             merge_overflow;

    // Resolver handoff.
    reg             res_start, res_busy, res_bank;
    reg [LAB_W-1:0] res_n;
    reg             res_ov;

    // Read ports (one address each; the bank mux selects the array).
    wire [LAB_W-1:0] parent_at_find =
        scan_bank ? parent1[find_ptr] : parent0[find_ptr];
    wire [3:0] rank_at_a =
        scan_bank ? rank1[root_a] : rank0[root_a];
    wire [3:0] rank_at_b =
        scan_bank ? rank1[root_b] : rank0[root_b];
    wire [STAT_W-1:0] stats_at_hi =
        scan_bank ? stats1[hi_root] : stats0[hi_root];
    wire [STAT_W-1:0] stats_at_lo =
        scan_bank ? stats1[lo_root] : stats0[lo_root];
    wire [STAT_W-1:0] stats_at_root =
        scan_bank ? stats1[chosen] : stats0[chosen];

    wire [17:0] run_len = {9'd0, cur_end} - {9'd0, cur_start} + 18'd1;
    wire [STAT_W-1:0] run_stat = stat_run(
        cur_peak, cur_start, cur_end, cur_y, run_len,
        cur_sw, cur_sx, cur_sy
    );

    wire ev_match = !ev_empty && (ev_head_fid == cur_fid);
    wire frame_done = ev_match && (fifo_empty || (head_fid != cur_fid));

    // The event is written at the same edge as the frame's last run, so a
    // matching event plus a run of the next frame is enough to close frame N.
    wire orphan = !fifo_empty && (head_fid != cur_fid) &&
                  (ev_empty || (ev_head_fid != cur_fid));

    reg [12:0] orphan_cnt;
    reg        force_final;
    reg [1:0]  force_fid;

    wire fifo_pop = (state == S_WAIT) && !frame_done && !fifo_empty &&
                    (head_fid == cur_fid);
    wire ev_pop = (state == S_FINAL) && !res_busy && !force_final;

    integer ev_i;
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            fifo_wr <= {FIFO_AW{1'b0}};
            fifo_rd <= {FIFO_AW{1'b0}};
            fifo_count <= {FIFO_CW{1'b0}};
            fifo_head_q <= {FIFO_W{1'b0}};
            ev_count <= 4'd0;
        end else begin
            if (fifo_push) fifo_wr <= fifo_wr + 1'b1;
            if (fifo_pop)  fifo_rd <= fifo_rd + 1'b1;

            if (fifo_push && !fifo_pop)
                fifo_count <= fifo_count + 1'b1;
            else if (!fifo_push && fifo_pop)
                fifo_count <= fifo_count - 1'b1;

            // Head word: write-through when the queue was empty (or holds only
            // the entry being popped), otherwise prefetch the next entry.
            if (fifo_push && fifo_empty)
                fifo_head_q <= fifo_wdata;
            else if (fifo_push && fifo_pop && (fifo_count == 1))
                fifo_head_q <= fifo_wdata;
            else if (fifo_pop)
                fifo_head_q <= fifo_mem[fifo_rd + 1'b1];

            case ({ev_push, ev_pop})
                2'b10: begin
                    ev_mem[ev_count[2:0]] <= {frame_fid, ev_ov};
                    ev_count <= ev_count + 1'b1;
                end
                2'b01: begin
                    for (ev_i = 0; ev_i < EV_DEPTH-1; ev_i = ev_i + 1)
                        ev_mem[ev_i] <= ev_mem[ev_i+1];
                    ev_count <= ev_count - 1'b1;
                end
                2'b11: begin
                    for (ev_i = 0; ev_i < EV_DEPTH-1; ev_i = ev_i + 1)
                        ev_mem[ev_i] <= ev_mem[ev_i+1];
                    ev_mem[ev_count - 1'b1] <= {frame_fid, ev_ov};
                end
                default: ;
            endcase
        end
    end

    wire rank_ge = (rank_a >= rank_b);
    wire [LAB_W-1:0] link_hi = rank_ge ? root_a : root_b;
    wire [LAB_W-1:0] link_lo = rank_ge ? root_b : root_a;
    wire [3:0] link_rank = rank_ge ?
        ((rank_a == rank_b) ? (rank_a + 1'b1) : rank_a) : rank_b;

    // --------------------------------------- label / stats / run write ports
    // Combinational enables gated on the FSM state, memory write in a block
    // with no reset so the arrays map to LUTRAM.
    reg              par_we, rank_we, stat_we, runs_we;
    reg              par_bank, rank_bank, stat_bank, runs_bank;
    reg [LAB_W-1:0]  par_addr, par_wdata;
    reg [LAB_W-1:0]  rank_addr;
    reg [3:0]        rank_wdata;
    reg [LAB_W-1:0]  stat_addr;
    reg [STAT_W-1:0]  stat_wdata;
    reg [RUN_AW-1:0] runs_addr;
    reg [26:0]       runs_wdata;

    always @* begin
        par_we = 1'b0;
        par_bank = scan_bank;
        par_addr = {LAB_W{1'b0}};
        par_wdata = {LAB_W{1'b0}};
        rank_we = 1'b0;
        rank_bank = scan_bank;
        rank_addr = {LAB_W{1'b0}};
        rank_wdata = 4'd0;
        stat_we = 1'b0;
        stat_bank = scan_bank;
        stat_addr = {LAB_W{1'b0}};
        stat_wdata = {STAT_W{1'b0}};
        runs_we = 1'b0;
        runs_bank = cur_bank;
        runs_addr = {RUN_AW{1'b0}};
        runs_wdata = 27'd0;

        if (state == S_ULINK_C && (root_a != root_b)) begin
            par_we = 1'b1;
            par_addr = link_lo;
            par_wdata = link_hi;
            rank_we = 1'b1;
            rank_addr = link_hi;
            rank_wdata = link_rank;
        end

        if (state == S_USTAT_W) begin
            stat_we = 1'b1;
            stat_addr = hi_root;
            stat_wdata = stat_merge(stat_a, stat_b);
        end else if (state == S_STAT_WR) begin
            stat_we = 1'b1;
            stat_addr = find_ptr;
            stat_wdata = stat_merge(stat_a, run_stat);
        end

        if (state == S_ALLOC && (label_count < (MAX_LABELS - 1))) begin
            par_we = 1'b1;
            par_addr = label_count + 1'b1;
            par_wdata = label_count + 1'b1;
            rank_we = 1'b1;
            rank_addr = label_count + 1'b1;
            rank_wdata = 4'd0;
            stat_we = 1'b1;
            stat_addr = label_count + 1'b1;
            stat_wdata = run_stat;
        end

        if (state == S_WRITE && (label_for_run != {LAB_W{1'b0}}) &&
            (cur_count < MAX_RUNS)) begin
            runs_we = 1'b1;
            runs_addr = cur_count;
            runs_wdata = {label_for_run, cur_end, cur_start};
        end
    end

    always @(posedge clk) begin
        if (par_we) begin
            if (par_bank) parent1[par_addr] <= par_wdata;
            else          parent0[par_addr] <= par_wdata;
        end
        if (rank_we) begin
            if (rank_bank) rank1[rank_addr] <= rank_wdata;
            else           rank0[rank_addr] <= rank_wdata;
        end
        if (stat_we) begin
            if (stat_bank) stats1[stat_addr] <= stat_wdata;
            else           stats0[stat_addr] <= stat_wdata;
        end
        if (runs_we) begin
            if (runs_bank) runs1[runs_addr] <= runs_wdata;
            else           runs0[runs_addr] <= runs_wdata;
        end
    end

    // One write port per array; the bank select is constant per operation.
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state <= S_WAIT;
            cur_start <= 9'd0; cur_end <= 9'd0; cur_peak <= 27'sd0;
            cur_y <= 8'd0; cur_row <= 8'd0; cur_fid <= 2'd0;
            cur_sw <= {SW_W{1'b0}}; cur_sx <= {SX_W{1'b0}};
            cur_sy <= {SY_W{1'b0}};
            chosen <= {LAB_W{1'b0}}; chosen_valid <= 1'b0;
            find_ptr <= {LAB_W{1'b0}}; find_root <= {LAB_W{1'b0}};
            find_depth <= 4'd0; find_ret <= S_WAIT;
            union_other <= {LAB_W{1'b0}};
            root_a <= {LAB_W{1'b0}}; root_b <= {LAB_W{1'b0}};
            hi_root <= {LAB_W{1'b0}}; lo_root <= {LAB_W{1'b0}};
            rank_a <= 4'd0; rank_b <= 4'd0;
            stat_a <= {STAT_W{1'b0}}; stat_b <= {STAT_W{1'b0}};
            label_for_run <= {LAB_W{1'b0}};
            label_count <= {LAB_W{1'b0}};
            merge_overflow <= 1'b0;
            prev_count <= {RUN_AW{1'b0}}; cur_count <= {RUN_AW{1'b0}};
            scan_ptr <= {RUN_AW{1'b0}}; prev_addr <= {RUN_AW{1'b0}};
            scan_bank <= 1'b0; prev_bank <= 1'b1; cur_bank <= 1'b0;
            res_start <= 1'b0; res_bank <= 1'b0;
            res_n <= {LAB_W{1'b0}}; res_ov <= 1'b0;
            orphan_cnt <= 13'd0; force_final <= 1'b0; force_fid <= 2'd0;
        end else begin
            res_start <= 1'b0;   // one-cycle pulse by default

            case (state)
                S_WAIT: begin
                    force_final <= 1'b0;
                    if (frame_done) begin
                        orphan_cnt <= 13'd0;
                        state <= S_FINAL;
                    end else if (fifo_pop) begin
                        orphan_cnt <= 13'd0;
                        cur_start <= head_start;
                        cur_end   <= head_end;
                        cur_peak  <= head_peak;
                        cur_y     <= head_y;
                        cur_sw    <= head_sw;
                        cur_sx    <= head_sx;
                        cur_sy    <= head_sy;
                        state     <= S_ROW;
                    end else if (orphan) begin
                        // Safety net: an event should always precede the next
                        // frame's first run.  If it is missing, close the frame
                        // instead of deadlocking.
                        if (orphan_cnt == 13'h1FFF) begin
                            orphan_cnt <= 13'd0;
                            force_final <= 1'b1;
                            force_fid   <= head_fid;
                            merge_overflow <= 1'b1;
                            state <= S_FINAL;
                        end else begin
                            orphan_cnt <= orphan_cnt + 1'b1;
                        end
                    end else begin
                        orphan_cnt <= 13'd0;
                    end
                end

                S_ROW: begin
                    if (cur_y != cur_row) begin
                        if (cur_y == (cur_row + 8'd1)) begin
                            prev_count <= cur_count;
                            cur_count  <= {RUN_AW{1'b0}};
                            prev_bank  <= cur_bank;
                            cur_bank   <= prev_bank;
                        end else begin
                            // At least one empty row sits between the two
                            // occupied rows: nothing in the old list can be
                            // 8-adjacent to this row.
                            prev_count <= {RUN_AW{1'b0}};
                            cur_count  <= {RUN_AW{1'b0}};
                        end
                        cur_row  <= cur_y;
                        scan_ptr <= {RUN_AW{1'b0}};
                        prev_addr <= {RUN_AW{1'b0}};
                    end else begin
                        // Same row: restart the overlap search from the first
                        // previous-row run that may still overlap this run.
                        prev_addr <= scan_ptr;
                    end
                    chosen <= {LAB_W{1'b0}};
                    chosen_valid <= 1'b0;
                    state <= S_ADV;
                end

                S_ADV: begin
                    if ((prev_addr < prev_count) &&
                        (({1'b0, pv_end} + 19'd1) < {10'd0, cur_start})) begin
                        prev_addr <= prev_addr + 1'b1;
                        scan_ptr  <= scan_ptr + 1'b1;
                    end else begin
                        // prev_addr is now the first run that may overlap this
                        // run; keep scan_ptr there for the next current run.
                        state <= S_SCAN;
                    end
                end

                S_SCAN: begin
                    if (prev_addr < prev_count) begin
                        if (pv_label == {LAB_W{1'b0}}) begin
                            prev_addr <= prev_addr + 1'b1;
                        end else if (pv_start <= (cur_end + 9'd1)) begin
                            if (!chosen_valid) begin
                                chosen <= pv_label;
                                chosen_valid <= 1'b1;
                                prev_addr <= prev_addr + 1'b1;
                            end else if (pv_label == chosen) begin
                                prev_addr <= prev_addr + 1'b1;
                            end else begin
                                union_other <= pv_label;
                                find_ptr <= chosen;
                                find_depth <= 4'd0;
                                find_ret <= S_UFIND_B;
                                prev_addr <= prev_addr + 1'b1;
                                state <= S_FIND;
                            end
                        end else begin
                            // Past this run: the previous-run list is sorted.
                            if (!chosen_valid) state <= S_ALLOC;
                            else begin
                                find_ptr <= chosen;
                                find_depth <= 4'd0;
                                find_ret <= S_FIND_ROOT;
                                state <= S_FIND;
                            end
                        end
                    end else begin
                        if (!chosen_valid) state <= S_ALLOC;
                        else begin
                            find_ptr <= chosen;
                            find_depth <= 4'd0;
                            find_ret <= S_FIND_ROOT;
                            state <= S_FIND;
                        end
                    end
                end

                S_FIND: begin
                    if (parent_at_find == find_ptr) begin
                        find_root <= find_ptr;
                        state <= find_ret;
                    end else begin
                        find_ptr <= parent_at_find;
                        if (find_depth == 4'd15) begin
                            merge_overflow <= 1'b1;
                            find_root <= find_ptr;
                            state <= find_ret;
                        end else begin
                            find_depth <= find_depth + 1'b1;
                        end
                    end
                end

                S_UFIND_B: begin
                    root_a <= find_root;
                    find_ptr <= union_other;
                    find_depth <= 4'd0;
                    find_ret <= S_ULINK_A;
                    state <= S_FIND;
                end

                S_ULINK_A: begin
                    root_b <= find_root;
                    rank_a <= rank_at_a;
                    state <= S_ULINK_B;
                end

                S_ULINK_B: begin
                    rank_b <= rank_at_b;
                    state <= S_ULINK_C;
                end

                S_ULINK_C: begin
                    if (root_a == root_b) begin
                        state <= S_SCAN;
                    end else begin
                        hi_root <= link_hi;
                        lo_root <= link_lo;
                        state <= S_USTAT_A;
                    end
                end

                S_USTAT_A: begin
                    stat_a <= stats_at_hi;
                    state <= S_USTAT_B;
                end

                S_USTAT_B: begin
                    stat_b <= stats_at_lo;
                    state <= S_USTAT_W;
                end

                S_USTAT_W: begin
                    state <= S_SCAN;
                end

                S_FIND_ROOT: begin
                    chosen <= find_root;       // reuse as the run's root label
                    find_ptr <= find_root;
                    state <= S_STAT_RD;
                end

                S_STAT_RD: begin
                    stat_a <= stats_at_root;
                    state <= S_STAT_WR;
                end

                S_STAT_WR: begin
                    label_for_run <= find_ptr;
                    state <= S_WRITE;
                end

                S_ALLOC: begin
                    if (label_count < (MAX_LABELS - 1)) begin
                        label_count <= label_count + 1'b1;
                        label_for_run <= label_count + 1'b1;
                    end else begin
                        merge_overflow <= 1'b1;
                        label_for_run <= {LAB_W{1'b0}};
                    end
                    state <= S_WRITE;
                end

                S_WRITE: begin
                    if (label_for_run != {LAB_W{1'b0}}) begin
                        if (cur_count < MAX_RUNS)
                            cur_count <= cur_count + 1'b1;
                        else
                            merge_overflow <= 1'b1;
                    end
                    state <= S_WAIT;
                end

                S_FINAL: begin
                    if (!res_busy) begin
                        res_bank <= scan_bank;
                        res_n    <= label_count;
                        res_ov   <= (force_final ? 1'b0 : ev_head_ov) |
                                    merge_overflow;
                        res_start <= 1'b1;
                        scan_bank <= ~scan_bank;
                        label_count <= {LAB_W{1'b0}};
                        merge_overflow <= 1'b0;
                        prev_count <= {RUN_AW{1'b0}};
                        cur_count  <= {RUN_AW{1'b0}};
                        cur_y <= 8'd0;
                        cur_row <= 8'd0;
                        scan_ptr <= {RUN_AW{1'b0}};
                        prev_addr <= {RUN_AW{1'b0}};
                        if (force_final) begin
                            cur_fid <= force_fid;
                            force_final <= 1'b0;
                        end else begin
                            cur_fid <= cur_fid + 1'b1;
                        end
                        state <= S_WAIT;
                    end
                end

                default: state <= S_WAIT;
            endcase
        end
    end

    // -------------------------------------------------------------- resolver
    localparam [1:0] R_IDLE = 2'd0;
    localparam [1:0] R_SCAN = 2'd1;
    localparam [1:0] R_CENT = 2'd2;
    localparam [1:0] R_OUT  = 2'd3;

    reg [1:0]  rstate;
    reg [LAB_CW-1:0] rL;
    reg [15:0] rcount;

    // Top-N_ROI candidate set.  The arrays are sized for the 8-channel
    // deployment interface; only entries 0..N_ROI-1 are ever filled, so a
    // smaller N_ROI leaves the remaining outputs at zero.
    localparam integer TOPK_W = 8;
    localparam integer CIDX_W = $clog2(N_ROI);
    localparam integer JB     = $clog2(2 * N_ROI);

    reg [TOPK_W-1:0]  t_v;
    reg [STAT_W-1:0]  t_stat [0:TOPK_W-1];

    wire [STAT_W-1:0] res_stat =
        res_bank ? stats1[rL[LAB_W-1:0]] : stats0[rL[LAB_W-1:0]];
    wire [LAB_W-1:0] res_parent =
        res_bank ? parent1[rL[LAB_W-1:0]] : parent0[rL[LAB_W-1:0]];

    wire [26:0] c_peak = res_stat[78:52];
    wire [17:0] c_area = res_stat[17:0];

    // Packed component word:
    //   {cy_q4[11:0], cx_q4[12:0], area[17:0], ymax[7:0], ymin[7:0],
    //    xmax[8:0], xmin[8:0], peak[26:0]}
    // cx/cy are Q4 weighted centroids in the CCL input coordinate frame.
    function [103:0] pack_comp;
        input valid;
        input [STAT_W-1:0] st;
        input [12:0] cx;
        input [12:0] cy;
        reg [26:0] pk;
        reg [8:0]  x0, x1;
        reg [7:0]  y0, y1;
        reg [17:0] ar;
        begin
            if (!valid) begin
                pack_comp = 104'd0;
            end else begin
                pk = st[78:52];
                x0 = st[51:43]; x1 = st[42:34];
                y0 = st[33:26]; y1 = st[25:18];
                ar = st[17:0];
                pack_comp = {cy[11:0], cx, ar, y1, y0, x1, x0, pk};
            end
        end
    endfunction

    // Small accessors so the insertion compare never needs a part-select of
    // an unpacked-array element (portable across Verilog-2001 tools).
    function [26:0] stat_peak;
        input [STAT_W-1:0] st;
        begin
            stat_peak = st[78:52];
        end
    endfunction

    function [17:0] stat_area;
        input [STAT_W-1:0] st;
        begin
            stat_area = st[17:0];
        end
    endfunction

    // Insertion position for a new component: first slot where the candidate
    // beats the resident entry (peak desc, then area desc; ties keep the
    // resident/earlier label).  If every slot is full and better, the
    // insertion index is N_ROI and the candidate is discarded.
    reg [CIDX_W-1:0] ins_idx;
    reg              ins_valid;
    integer          si;
    integer          ri;
    always @* begin
        ins_idx = {CIDX_W{1'b0}};
        ins_valid = 1'b0;
        for (si = 0; si < N_ROI; si = si + 1) begin
            if (!ins_valid &&
                (!t_v[si] ||
                 (c_peak > stat_peak(t_stat[si])) ||
                 ((c_peak == stat_peak(t_stat[si])) &&
                  (c_area > stat_area(t_stat[si]))))) begin
                ins_idx = si[CIDX_W-1:0];
                ins_valid = 1'b1;
            end
        end
    end

    // Weighted centroid for the selected components.  The Q4 quotient is
    // bounded by 16*(W-1)+15 (13 bits), so a 13-step binary search finds
    // floor(16*sx/sw).  Each step subtracts a shifted denominator instead of
    // multiplying the trial quotient; one round-half-up step follows.  The
    // result is the subpixel centre scaled by 16.  2*N_ROI jobs run
    // sequentially: {component index, axis}.
    reg [12:0] cx_stat [0:TOPK_W-1];
    reg [12:0] cy_stat [0:TOPK_W-1];
    reg [JB-1:0] job;
    reg [3:0] bit_i;       // 13 = load/check, 12..0 = search bit
    reg [12:0] qacc;
    reg [57:0] cent_rem;

    wire [CIDX_W-1:0] sel_idx = job[JB-1:1];
    reg [STAT_W-1:0] sel_stat;
    reg sel_v;
    always @* begin
        sel_stat = t_stat[sel_idx];
        sel_v    = t_v[sel_idx];
    end

    wire [SW_W-1:0] sel_sw = sel_stat[230:187];
    wire [SX_W-1:0] sel_sx = sel_stat[186:133];
    wire [SY_W-1:0] sel_sy = sel_stat[132:79];
    wire [53:0] div_num = job[0] ? sel_sy : sel_sx;
    wire [43:0] div_den = sel_sw;

    wire [12:0] q_bit  = 13'd1 << bit_i;
    wire [57:0] den_shift = {14'd0, div_den} << bit_i;
    wire        cent_accept = (cent_rem >= den_shift);
    wire [57:0] cent_rem_next = cent_accept ? (cent_rem - den_shift) : cent_rem;
    wire [12:0] cent_qnext = cent_accept ? (qacc | q_bit) : qacc;
    wire [58:0] cent_rem_x2 = {cent_rem_next, 1'b0};
    wire [58:0] div_den_x    = {15'd0, div_den};
    wire [12:0] cent_qfinal = (cent_rem_x2 >= div_den_x)
                              ? (cent_qnext + 13'd1) : cent_qnext;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            rstate <= R_IDLE;
            rL <= {LAB_CW{1'b0}};
            rcount <= 16'd0;
            t_v <= {TOPK_W{1'b0}};
            for (ri = 0; ri < TOPK_W; ri = ri + 1)
                t_stat[ri] <= {STAT_W{1'b0}};
            res_busy <= 1'b0;
            out_valid <= 1'b0;
            out_count <= 16'd0;
            out_c0 <= 104'd0; out_c1 <= 104'd0;
            out_c2 <= 104'd0; out_c3 <= 104'd0;
            out_c4 <= 104'd0; out_c5 <= 104'd0;
            out_c6 <= 104'd0; out_c7 <= 104'd0;
            out_overflow <= 1'b0;
            for (ri = 0; ri < TOPK_W; ri = ri + 1) begin
                cx_stat[ri] <= 13'd0;
                cy_stat[ri] <= 13'd0;
            end
            job <= {JB{1'b0}}; bit_i <= 4'd13; qacc <= 13'd0; cent_rem <= 58'd0;
        end else begin
            out_valid <= 1'b0;

            if (res_start && !res_busy) begin
                rstate <= R_SCAN;
                rL <= {{(LAB_CW-LAB_W){1'b0}}, 1'b1};
                rcount <= 16'd0;
                t_v <= {TOPK_W{1'b0}};
                for (ri = 0; ri < TOPK_W; ri = ri + 1)
                    t_stat[ri] <= {STAT_W{1'b0}};
                res_busy <= 1'b1;
            end else if (res_busy) begin
                case (rstate)
                    R_SCAN: begin
                        if (rL <= {1'b0, res_n}) begin
                            if ((res_parent == rL[LAB_W-1:0]) &&
                                (res_stat[17:0] != 18'd0)) begin
                                rcount <= rcount + 1'b1;
                                // Shift-and-insert into the top-N_ROI list.
                                // ins_valid is low when the list is full and
                                // the candidate is not better than any entry.
                                if (ins_valid) begin
                                    for (ri = N_ROI-1; ri >= 0; ri = ri - 1) begin
                                        if (ri > ins_idx) begin
                                            t_stat[ri] <= t_stat[ri-1];
                                            t_v[ri]    <= t_v[ri-1];
                                        end else if (ri == ins_idx) begin
                                            t_stat[ri] <= res_stat;
                                            t_v[ri]    <= 1'b1;
                                        end
                                    end
                                end
                            end
                            rL <= rL + 1'b1;
                        end else begin
                            rstate <= R_CENT;
                            job <= {JB{1'b0}};
                            bit_i <= 4'd13;
                            qacc <= 13'd0;
                            cent_rem <= 58'd0;
                            for (ri = 0; ri < TOPK_W; ri = ri + 1) begin
                                cx_stat[ri] <= 13'd0;
                                cy_stat[ri] <= 13'd0;
                            end
                        end
                    end

                    R_CENT: begin
                        if (bit_i == 4'd13) begin
                            if (!sel_v || (div_den == 44'd0)) begin
                                if (job == (2*N_ROI-1)) rstate <= R_OUT;
                                else begin
                                    job <= job + 1'b1;
                                    bit_i <= 4'd13;
                                    qacc <= 13'd0;
                                    cent_rem <= 58'd0;
                                end
                            end else begin
                                bit_i <= 4'd12;
                                qacc <= 13'd0;
                                cent_rem <= {div_num, 4'd0};
                            end
                        end else begin
                            if (cent_accept) begin
                                qacc <= cent_qnext;
                                cent_rem <= cent_rem_next;
                            end
                            if (bit_i == 4'd0) begin
                                if (job[0])
                                    cy_stat[sel_idx] <= cent_qfinal;
                                else
                                    cx_stat[sel_idx] <= cent_qfinal;
                                if (job == (2*N_ROI-1)) rstate <= R_OUT;
                                else begin
                                    job <= job + 1'b1;
                                    bit_i <= 4'd13;
                                    qacc <= 13'd0;
                                    cent_rem <= 58'd0;
                                end
                            end else begin
                                bit_i <= bit_i - 1'b1;
                            end
                        end
                    end

                    R_OUT: begin
                        out_count <= rcount;
                        out_c0 <= pack_comp(t_v[0], t_stat[0], cx_stat[0], cy_stat[0]);
                        out_c1 <= pack_comp(t_v[1], t_stat[1], cx_stat[1], cy_stat[1]);
                        out_c2 <= pack_comp(t_v[2], t_stat[2], cx_stat[2], cy_stat[2]);
                        out_c3 <= pack_comp(t_v[3], t_stat[3], cx_stat[3], cy_stat[3]);
                        out_c4 <= pack_comp(t_v[4], t_stat[4], cx_stat[4], cy_stat[4]);
                        out_c5 <= pack_comp(t_v[5], t_stat[5], cx_stat[5], cy_stat[5]);
                        out_c6 <= pack_comp(t_v[6], t_stat[6], cx_stat[6], cy_stat[6]);
                        out_c7 <= pack_comp(t_v[7], t_stat[7], cx_stat[7], cy_stat[7]);
                        out_overflow <= res_ov;
                        out_valid <= 1'b1;
                        res_busy <= 1'b0;
                        rstate <= R_IDLE;
                    end

                    default: rstate <= R_IDLE;
                endcase
            end
        end
    end
endmodule
