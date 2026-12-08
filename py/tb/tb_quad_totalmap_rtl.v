`timescale 1ns/1ps
// S2-G-lite: 4-lane frame-replay total map, 960x448, two frames.
// Each frame is checked against the same reference; frame 2 exercises the
// per-frame restart protocol (single-cycle start pulses).
module tb_quad_totalmap_rtl;
    localparam integer WO = 960;
    localparam integer HO = 448;
    localparam integer NPIX = WO * HO;

    reg clk = 0;
    reg rst_n = 0;
    reg start = 0;
    wire out_valid;
    wire [15:0] out_data;
    wire [9:0]  out_x;
    wire [8:0]  out_y;
    wire frame_end;

    quad_totalmap_top #(
        .TL_FILE("G:/python-G/phd/photo/py/data/stage3/laneL.mem"),
        .TR_FILE("G:/python-G/phd/photo/py/data/stage3/laneR.mem"),
        .BL_FILE("G:/python-G/phd/photo/py/data/stage3/laneBL.mem"),
        .BR_FILE("G:/python-G/phd/photo/py/data/stage3/laneBR.mem"),
        .TL_SX_FILE("G:/python-G/phd/photo/py/data/stage3/mb_l_sx.mem"),
        .TL_SY_FILE("G:/python-G/phd/photo/py/data/stage3/mb_l_sy.mem"),
        .TR_SX_FILE("G:/python-G/phd/photo/py/data/stage3/mb_r_sx.mem"),
        .TR_SY_FILE("G:/python-G/phd/photo/py/data/stage3/mb_r_sy.mem"),
        .BL_SX_FILE("G:/python-G/phd/photo/py/data/stage3/mb_bl_sx.mem"),
        .BL_SY_FILE("G:/python-G/phd/photo/py/data/stage3/mb_bl_sy.mem"),
        .BR_SX_FILE("G:/python-G/phd/photo/py/data/stage3/mb_br_sx.mem"),
        .BR_SY_FILE("G:/python-G/phd/photo/py/data/stage3/mb_br_sy.mem"),
        .WGT_FILE("G:/python-G/phd/photo/py/data/stage3/feather_w.mem"),
        .W0_FILE("G:/python-G/phd/photo/py/data/stage3/mb_w0.mem"),
        .W1_FILE("G:/python-G/phd/photo/py/data/stage3/mb_w1.mem"),
        .W2_FILE("G:/python-G/phd/photo/py/data/stage3/mb_w2.mem"),
        .W3_FILE("G:/python-G/phd/photo/py/data/stage3/mb_w3.mem")
    ) dut (
        .clk(clk), .rst_n(rst_n), .start(start),
        .out_valid(out_valid), .out_data(out_data),
        .out_x(out_x), .out_y(out_y), .frame_end(frame_end)
    );

    reg [15:0] ref [0:NPIX-1];
    initial $readmemh("G:/python-G/phd/photo/py/data/stage3/ref_quad_totalmap.mem", ref);

    integer checked = 0;
    integer total = 0;
    integer errors = 0;
    integer frames = 0;
    reg [31:0] idx;
    reg [7:0] boot = 0;
    reg [7:0] drain = 0;

    // One start pulse after reset, then one pulse after frame 1 only.
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            boot <= 0;
            start <= 0;
        end else begin
            if (boot < 5) boot <= boot + 1;
            start <= 0;
            if (boot == 4) start <= 1;
            else if (frame_end && (frames == 0)) start <= 1;
        end
    end

    always @(posedge clk) begin
        if (out_valid) begin
            idx = out_y * WO + out_x;
            if ((^out_data) === 1'bx) begin
                errors = errors + 1;
                if (errors < 8) $display("QUAD_TM_X idx=%0d", idx);
            end
            if (idx !== checked) begin
                errors = errors + 1;
                if (errors < 8)
                    $display("QUAD_TM_ORDER got_idx=%0d exp_idx=%0d", idx, checked);
            end else if (out_data !== ref[idx]) begin
                errors = errors + 1;
                if (errors < 8)
                    $display("MISMATCH frames=%0d y=%0d x=%0d got=%0d exp=%0d",
                             frames, out_y, out_x, out_data, ref[idx]);
            end
            checked = checked + 1;
            total = total + 1;
        end

        if (frame_end) begin
            if (checked !== NPIX) begin
                errors = errors + 1;
                $display("QUAD_TM_FRAME_END_BAD frames=%0d checked=%0d", frames, checked);
            end else begin
                $display("QUAD_TM_FRAME frames=%0d checked=%0d t=%0d", frames + 1, checked, $time);
            end
            checked = 0;
            frames = frames + 1;
            if (frames == 2) drain = 1;
        end

        if (drain != 0) begin
            drain = drain + 1;
            if (drain > 6) begin
                if (out_valid) begin
                    errors = errors + 1;
                    $display("QUAD_TM_TAIL y=%0d x=%0d", out_y, out_x);
                end
                $display("QUAD_TM DONE checked=%0d errors=%0d frames=%0d t=%0d",
                         total, errors, frames, $time);
                $finish;
            end
        end
    end

    initial begin
        clk = 0;
        forever #5 clk = ~clk;
    end

    initial begin
        rst_n = 0;
        #100;
        rst_n = 1;
        #400000000;
        $display("QUAD_TM TIMEOUT checked=%0d errors=%0d frames=%0d",
                 total, errors, frames);
        $finish;
    end
endmodule
