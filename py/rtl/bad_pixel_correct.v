`timescale 1ns/1ps
module bad_pixel_correct #(
    parameter integer W = 512,
    parameter integer H = 256,
    parameter         DEAD_FILE = "dead.mem"
)(
    input  wire        clk,
    input  wire        rst_n,
    input  wire        in_valid,
    input  wire [15:0] in_data,
    input  wire        in_sof,
    input  wire        in_eol,
    output reg         out_valid,
    output reg  [15:0] out_data,
    output reg  [9:0]  out_x,
    output reg  [8:0]  out_y
);
    wire        win_valid;
    wire [15:0] w00, w01, w02, w10, w11, w12, w20, w21, w22;
    wire [9:0]  win_x;
    wire [8:0]  win_y;

    win3x3 #(.W(W), .H(H)) u_win (
        .clk(clk), .rst_n(rst_n),
        .in_valid(in_valid), .in_data(in_data), .in_sof(in_sof), .in_eol(in_eol),
        .out_valid(win_valid),
        .w00(w00), .w01(w01), .w02(w02),
        .w10(w10), .w11(w11), .w12(w12),
        .w20(w20), .w21(w21), .w22(w22),
        .out_x(win_x), .out_y(win_y)
    );

    (* ram_style = "distributed" *) reg [0:0] dead [0:W*H-1];
`ifdef SYNTHESIS
    initial $readmemh(DEAD_FILE, dead);
`else
    integer i;
    initial begin
        for (i = 0; i < W*H; i = i + 1) dead[i] = 1'b0;
        $readmemh(DEAD_FILE, dead);
    end
`endif

    wire dead_bit = dead[win_y * W + win_x][0];

    // Median of 9 as a Batcher odd-even sorting network, split into two
    // pipeline stages (levels 0-4 then 5-8) to close 50 MHz.
    reg [15:0] s [0:8];
    reg [15:0] t;
    always @* begin
        s[0]=w00; s[1]=w01; s[2]=w02;
        s[3]=w10; s[4]=w11; s[5]=w12;
        s[6]=w20; s[7]=w21; s[8]=w22;
        if (s[0] > s[1]) begin t=s[0]; s[0]=s[1]; s[1]=t; end
        if (s[2] > s[3]) begin t=s[2]; s[2]=s[3]; s[3]=t; end
        if (s[4] > s[5]) begin t=s[4]; s[4]=s[5]; s[5]=t; end
        if (s[6] > s[7]) begin t=s[6]; s[6]=s[7]; s[7]=t; end
        if (s[0] > s[2]) begin t=s[0]; s[0]=s[2]; s[2]=t; end
        if (s[1] > s[3]) begin t=s[1]; s[1]=s[3]; s[3]=t; end
        if (s[4] > s[6]) begin t=s[4]; s[4]=s[6]; s[6]=t; end
        if (s[5] > s[7]) begin t=s[5]; s[5]=s[7]; s[7]=t; end
        if (s[1] > s[2]) begin t=s[1]; s[1]=s[2]; s[2]=t; end
        if (s[5] > s[6]) begin t=s[5]; s[5]=s[6]; s[6]=t; end
        if (s[0] > s[4]) begin t=s[0]; s[0]=s[4]; s[4]=t; end
        if (s[3] > s[7]) begin t=s[3]; s[3]=s[7]; s[7]=t; end
        if (s[2] > s[6]) begin t=s[2]; s[2]=s[6]; s[6]=t; end
        if (s[1] > s[5]) begin t=s[1]; s[1]=s[5]; s[5]=t; end
        if (s[0] > s[8]) begin t=s[0]; s[0]=s[8]; s[8]=t; end
        if (s[2] > s[4]) begin t=s[2]; s[2]=s[4]; s[4]=t; end
        if (s[3] > s[5]) begin t=s[3]; s[3]=s[5]; s[5]=t; end
    end

    reg [15:0] s1 [0:8];
    reg [15:0] ctr1;
    reg        dv1, db1;
    reg [9:0]  dx1;
    reg [8:0]  dy1;
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            s1[0] <= 0; s1[1] <= 0; s1[2] <= 0; s1[3] <= 0; s1[4] <= 0;
            s1[5] <= 0; s1[6] <= 0; s1[7] <= 0; s1[8] <= 0;
            ctr1 <= 0; dv1 <= 0; db1 <= 0; dx1 <= 0; dy1 <= 0;
        end else begin
            s1[0] <= s[0]; s1[1] <= s[1]; s1[2] <= s[2];
            s1[3] <= s[3]; s1[4] <= s[4]; s1[5] <= s[5];
            s1[6] <= s[6]; s1[7] <= s[7]; s1[8] <= s[8];
            ctr1 <= w11;
            dv1 <= win_valid; db1 <= dead_bit;
            dx1 <= win_x; dy1 <= win_y;
        end
    end

    reg [15:0] m [0:8];
    reg [15:0] u;
    always @* begin
        m[0]=s1[0]; m[1]=s1[1]; m[2]=s1[2];
        m[3]=s1[3]; m[4]=s1[4]; m[5]=s1[5];
        m[6]=s1[6]; m[7]=s1[7]; m[8]=s1[8];
        if (m[1] > m[2]) begin u=m[1]; m[1]=m[2]; m[2]=u; end
        if (m[3] > m[4]) begin u=m[3]; m[3]=m[4]; m[4]=u; end
        if (m[5] > m[6]) begin u=m[5]; m[5]=m[6]; m[6]=u; end
        if (m[4] > m[8]) begin u=m[4]; m[4]=m[8]; m[8]=u; end
        if (m[3] > m[5]) begin u=m[3]; m[3]=m[5]; m[5]=u; end
        if (m[2] > m[4]) begin u=m[2]; m[2]=m[4]; m[4]=u; end
        if (m[6] > m[8]) begin u=m[6]; m[6]=m[8]; m[8]=u; end
        if (m[1] > m[2]) begin u=m[1]; m[1]=m[2]; m[2]=u; end
        if (m[3] > m[4]) begin u=m[3]; m[3]=m[4]; m[4]=u; end
        if (m[5] > m[6]) begin u=m[5]; m[5]=m[6]; m[6]=u; end
        if (m[7] > m[8]) begin u=m[7]; m[7]=m[8]; m[8]=u; end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            out_valid <= 0; out_data <= 0; out_x <= 0; out_y <= 0;
        end else begin
            out_valid <= dv1;
            out_x <= dx1;
            out_y <= dy1;
            out_data <= (dv1 && db1) ? m[4] : ctr1;
        end
    end
endmodule
