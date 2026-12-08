`timescale 1ns/1ps
// S2-TOTALMAP: 2-lane mesh+bicubic + hard stitch, 960x256 = 245,760 px.
module tb_hires_totalmap_rtl;
    reg clk = 0;
    reg rst_n = 0;
    reg start = 0;
    wire out_valid;
    wire [15:0] out_data;
    wire [9:0]  out_x;
    wire [8:0]  out_y;
    wire frame_end;

    hires_totalmap_top #(
        .L_FILE("G:/python-G/phd/photo/py/data/stage3/laneL.mem"),
        .R_FILE("G:/python-G/phd/photo/py/data/stage3/laneR.mem"),
        .WGT_FILE("G:/python-G/phd/photo/py/data/stage3/feather_w.mem"),
        .L_SX_FILE("G:/python-G/phd/photo/py/data/stage3/mb_l_sx.mem"),
        .L_SY_FILE("G:/python-G/phd/photo/py/data/stage3/mb_l_sy.mem"),
        .R_SX_FILE("G:/python-G/phd/photo/py/data/stage3/mb_r_sx.mem"),
        .R_SY_FILE("G:/python-G/phd/photo/py/data/stage3/mb_r_sy.mem"),
        .W0_FILE("G:/python-G/phd/photo/py/data/stage3/mb_w0.mem"),
        .W1_FILE("G:/python-G/phd/photo/py/data/stage3/mb_w1.mem"),
        .W2_FILE("G:/python-G/phd/photo/py/data/stage3/mb_w2.mem"),
        .W3_FILE("G:/python-G/phd/photo/py/data/stage3/mb_w3.mem")
    ) dut (
        .clk(clk), .rst_n(rst_n), .start(start),
        .out_valid(out_valid), .out_data(out_data),
        .out_x(out_x), .out_y(out_y), .frame_end(frame_end)
    );

    reg [15:0] ref [0:960*256-1];
    initial $readmemh("G:/python-G/phd/photo/py/data/stage3/ref_hires_totalmap.mem", ref);

    integer checked = 0;
    integer errors = 0;
    integer frame_pulses = 0;
    reg tail = 0;
    reg frame_seen = 0;

    always @(posedge clk) begin
        if (out_valid) begin
            if (!tail) begin
                if ((out_y * 960 + out_x) !== checked) begin
                    errors = errors + 1;
                    if (errors < 8)
                        $display("HIRES_TM_ORDER got_idx=%0d exp_idx=%0d", out_y * 960 + out_x, checked);
                end else if (out_data !== ref[out_y * 960 + out_x]) begin
                    errors = errors + 1;
                    if (errors < 8)
                        $display("MISMATCH y=%0d x=%0d got=%0d exp=%0d",
                                 out_y, out_x, out_data, ref[out_y * 960 + out_x]);
                end
                checked = checked + 1;
                if (checked == 960 * 256) tail = 1;
            end else begin
                if (!frame_seen) begin
                    errors = errors + 1;
                    $display("HIRES_TM_TAIL_BEFORE_FRAME_END idx=%0d", out_y * 960 + out_x);
                end
                if ((out_y !== 0) || (out_x !== 0)) begin
                    errors = errors + 1;
                    if (errors < 8)
                        $display("HIRES_TM_TAIL idx=%0d", out_y * 960 + out_x);
                end else begin
                    $display("HIRES_TM DONE checked=%0d errors=%0d frames=%0d",
                             checked, errors, frame_pulses);
                    $finish;
                end
            end
        end
        if (frame_end) begin
            frame_pulses = frame_pulses + 1;
            if ((checked !== 960 * 256) || frame_seen) begin
                errors = errors + 1;
                $display("HIRES_TM_FRAME_END_BAD checked=%0d pulses=%0d", checked, frame_pulses);
            end else begin
                frame_seen = 1;
                $display("HIRES_TM_FRAME_END checked=%0d pulses=%0d", checked, frame_pulses);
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
        #100;
        start = 1;
        #200000000;
        $display("HIRES_TM TIMEOUT checked=%0d errors=%0d", checked, errors);
        $finish;
    end
endmodule
