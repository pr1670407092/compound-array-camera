`timescale 1ns/1ps
// S2-REG-REPLAY: hires_top consumes offline-exported registration.
// Default build: snapped C05 params (3,2,0,0) -> matches ref_hires_reg.mem.
// -d REG_FRAC: fractional keep (IX,IY,FX,FY)=(2,1,62362,65531) -> proves
// non-zero unsigned Q16 phase is consumed bit-exactly.
`include "G:/python-G/phd/photo/py/data/reg/reg_params.vh"
module tb_hires_reg_rtl;
    reg clk = 0;
    reg rst_n = 0;
    reg start = 0;
    wire out_valid;
    wire [15:0] out_data;
    wire [9:0]  out_x;
    wire [8:0]  out_y;
    wire frame_end;

    hires_top #(
        .L_FILE("G:/python-G/phd/photo/py/data/reg/laneL.mem"),
        .R_FILE("G:/python-G/phd/photo/py/data/reg/laneR.mem"),
        .WGT_FILE("G:/python-G/phd/photo/py/data/reg/feather_w.mem"),
        .IX_L(`REG_IX_L), .IY_L(`REG_IY_L), .FX_L(`REG_FX_L), .FY_L(`REG_FY_L),
`ifdef REG_FRAC
        .IX_R(`REG_IX_R_RAW), .IY_R(`REG_IY_R_RAW),
        .FX_R(`REG_FX_R_RAW), .FY_R(`REG_FY_R_RAW)
`else
        .IX_R(`REG_IX_R), .IY_R(`REG_IY_R),
        .FX_R(`REG_FX_R), .FY_R(`REG_FY_R)
`endif
    ) dut (
        .clk(clk), .rst_n(rst_n), .start(start),
        .out_valid(out_valid), .out_data(out_data),
        .out_x(out_x), .out_y(out_y), .frame_end(frame_end)
    );

    reg [15:0] ref [0:960*256-1];
    initial begin
`ifdef REG_FRAC
        $readmemh("G:/python-G/phd/photo/py/data/reg/ref_hires_reg_frac.mem", ref);
`else
        $readmemh("G:/python-G/phd/photo/py/data/reg/ref_hires_reg.mem", ref);
`endif
    end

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
                        $display("HIRES_REG_ORDER got_idx=%0d exp_idx=%0d", out_y * 960 + out_x, checked);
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
                    $display("HIRES_REG_TAIL_BEFORE_FRAME_END idx=%0d", out_y * 960 + out_x);
                end
                if ((out_y !== 0) || (out_x !== 0)) begin
                    errors = errors + 1;
                    if (errors < 8)
                        $display("HIRES_REG_TAIL idx=%0d", out_y * 960 + out_x);
                end else begin
`ifdef REG_FRAC
                    $display("HIRES_REGF DONE checked=%0d errors=%0d frames=%0d",
                             checked, errors, frame_pulses);
`else
                    $display("HIRES_REG DONE checked=%0d errors=%0d frames=%0d",
                             checked, errors, frame_pulses);
`endif
                    $finish;
                end
            end
        end
        if (frame_end) begin
            frame_pulses = frame_pulses + 1;
            if ((checked !== 960 * 256) || frame_seen) begin
                errors = errors + 1;
                $display("HIRES_REG_FRAME_END_BAD checked=%0d pulses=%0d", checked, frame_pulses);
            end else begin
                frame_seen = 1;
                $display("HIRES_REG_FRAME_END checked=%0d pulses=%0d", checked, frame_pulses);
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
        $display("HIRES_REG TIMEOUT checked=%0d errors=%0d", checked, errors);
        $finish;
    end
endmodule
