`timescale 1ns/1ps
// S2-REG-REPLAY: total-map path consumes identity L nodes + identity+S R
// nodes exported from the C05 lane pair.  No RTL datapath change.
module tb_hires_totalmap_reg_rtl;
    reg clk = 0;
    reg rst_n = 0;
    reg start = 0;
    wire out_valid;
    wire [15:0] out_data;
    wire [9:0]  out_x;
    wire [8:0]  out_y;
    wire frame_end;

    hires_totalmap_top #(
        .L_FILE("G:/python-G/phd/photo/py/data/reg/laneL.mem"),
        .R_FILE("G:/python-G/phd/photo/py/data/reg/laneR.mem"),
        .WGT_FILE("G:/python-G/phd/photo/py/data/reg/feather_w.mem"),
        .L_SX_FILE("G:/python-G/phd/photo/py/data/reg/mesh_l/sx33q.mem"),
        .L_SY_FILE("G:/python-G/phd/photo/py/data/reg/mesh_l/sy33q.mem"),
        .R_SX_FILE("G:/python-G/phd/photo/py/data/reg/mesh_r/sx33q.mem"),
        .R_SY_FILE("G:/python-G/phd/photo/py/data/reg/mesh_r/sy33q.mem"),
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
    initial $readmemh("G:/python-G/phd/photo/py/data/reg/ref_hires_totalmap_reg.mem", ref);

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
                        $display("HIRES_TM_REG_ORDER got_idx=%0d exp_idx=%0d", out_y * 960 + out_x, checked);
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
                    $display("HIRES_TM_REG_TAIL_BEFORE_FRAME_END idx=%0d", out_y * 960 + out_x);
                end
                if ((out_y !== 0) || (out_x !== 0)) begin
                    errors = errors + 1;
                    if (errors < 8)
                        $display("HIRES_TM_REG_TAIL idx=%0d", out_y * 960 + out_x);
                end else begin
                    $display("HIRES_TM_REG DONE checked=%0d errors=%0d frames=%0d",
                             checked, errors, frame_pulses);
                    $finish;
                end
            end
        end
        if (frame_end) begin
            frame_pulses = frame_pulses + 1;
            if ((checked !== 960 * 256) || frame_seen) begin
                errors = errors + 1;
                $display("HIRES_TM_REG_FRAME_END_BAD checked=%0d pulses=%0d", checked, frame_pulses);
            end else begin
                frame_seen = 1;
                $display("HIRES_TM_REG_FRAME_END checked=%0d pulses=%0d", checked, frame_pulses);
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
        $display("HIRES_TM_REG TIMEOUT checked=%0d errors=%0d", checked, errors);
        $finish;
    end
endmodule
