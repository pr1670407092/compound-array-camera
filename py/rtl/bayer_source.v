`timescale 1ns/1ps
// Bayer frame source with a registered-output ready/valid handshake.
// The ROM has one cycle of read latency, so a pixel is issued, captured into
// an output buffer two cycles later, and held there until `ready`. A pixel is
// never dropped when the downstream stalls.
module bayer_source #(
    parameter integer W = 128,
    parameter integer H = 128,
    parameter         FILE = "bayer.mem"
)(
    input  wire        clk,
    input  wire        rst_n,
    input  wire        start,
    input  wire        ready,
    output reg         valid,
    output wire [15:0] data,
    output reg         sof,
    output reg         eol,
    output reg  [9:0]  out_x,
    output reg  [8:0]  out_y,
    output reg         done
);
    reg [16:0] raddr;
`ifdef SYNTHESIS
    // XPM ROM avoids Vivado's RAMB36 ADDR15 cascade DRC on this 2 Mbit image.
    wire [15:0] rom_dout;
    xpm_memory_sprom #(
        .ADDR_WIDTH_A(17),
        .MEMORY_SIZE(16*W*H),
        .READ_DATA_WIDTH_A(16),
        .READ_LATENCY_A(1),
        .MEMORY_INIT_FILE(FILE),
        .MEMORY_INIT_PARAM(""),
        .USE_MEM_INIT(1),
        .MEMORY_PRIMITIVE("block")
    ) u_rom (
        .sleep(1'b0), .clka(clk), .rsta(1'b0), .ena(1'b1), .regcea(1'b1),
        .addra(raddr), .injectsbiterra(1'b0), .injectdbiterra(1'b0),
        .douta(rom_dout), .sbiterra(), .dbiterra()
    );
`else
    (* rom_style = "block" *) reg [15:0] img [0:W*H-1];
    initial $readmemh(FILE, img);
    reg [15:0] rom_dout;
    always @(posedge clk) rom_dout <= img[raddr];
`endif

    reg        running;
    reg [9:0]  nx, ny;          // next pixel to issue
    reg [1:0]  rdv;             // ROM read pipeline valid
    reg [9:0]  m_x;
    reg [8:0]  m_y;
    reg        m_sof, m_eol, m_last;

    reg        buf_valid;
    reg [15:0] buf_data;
    reg [9:0]  buf_x;
    reg [8:0]  buf_y;
    reg        buf_sof, buf_eol, buf_last;

    wire last_pixel = (nx == W - 1) && (ny == H - 1);
    wire buf_free = !buf_valid || ready;
    wire issue = running && !rdv[0] && !rdv[1] && buf_free;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            running <= 0; nx <= 0; ny <= 0; rdv <= 0;
            m_x <= 0; m_y <= 0; m_sof <= 0; m_eol <= 0; m_last <= 0;
            buf_valid <= 0; buf_data <= 0; buf_x <= 0; buf_y <= 0;
            buf_sof <= 0; buf_eol <= 0; buf_last <= 0;
            done <= 0;
            raddr <= 0;
        end else begin
            done <= 0;
            rdv <= {rdv[0], issue};

            if (start && !running) begin
                running <= 1;
                nx <= 0; ny <= 0;
                rdv <= 0;
                buf_valid <= 0;
            end else if (issue) begin
                raddr <= ny * W + nx;
                m_x <= nx;
                m_y <= ny;
                m_sof <= (nx == 0) && (ny == 0);
                m_eol <= (nx == W - 1);
                m_last <= last_pixel;
                if (last_pixel) begin
                    nx <= 0; ny <= 0;
                end else if (nx == W - 1) begin
                    nx <= 0; ny <= ny + 1;
                end else begin
                    nx <= nx + 1;
                end
                if (last_pixel) running <= 0;
            end

            // Consume the presented pixel; capture overrides if a new one
            // arrives on the same edge.
            if (buf_valid && ready) begin
                buf_valid <= 0;
                if (buf_last) done <= 1;
            end

            if (rdv[1]) begin
                buf_valid <= 1;
                buf_data <= rom_dout;
                buf_x <= m_x;
                buf_y <= m_y;
                buf_sof <= m_sof;
                buf_eol <= m_eol;
                buf_last <= m_last;
            end

        end
    end

    assign data = buf_data;

    always @* begin
        valid = buf_valid;
        sof   = buf_sof;
        eol   = buf_eol;
        out_x = buf_x;
        out_y = buf_y;
    end
endmodule
