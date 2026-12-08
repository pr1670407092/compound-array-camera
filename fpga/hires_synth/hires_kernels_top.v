`timescale 1ns/1ps
module hires_kernels_top (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        start,
    output wire        bic_valid,
    output wire [15:0] bic_data,
    output wire [9:0]  bic_x,
    output wire [8:0]  bic_y,
    output wire        bic_done,
    output wire        mesh_valid,
    output wire [15:0] mesh_data,
    output wire [9:0]  mesh_x,
    output wire [8:0]  mesh_y,
    output wire        mesh_done
);
    bicubic_shift #(
        .W(512), .H(256), .IX(1), .IY(0), .FX(32768), .FY(16384),
        .SRC_FILE("G:/python-G/phd/photo/py/data/sim/mesh/lane512.mem")
    ) u_bicubic (
        .clk(clk), .rst_n(rst_n), .start(start), .pause(1'b0),
        .out_valid(bic_valid), .out_data(bic_data), .out_x(bic_x), .out_y(bic_y), .done(bic_done)
    );

    mesh_bilinear_lane #(
        .W(512), .H(256), .NX(33),
        .SRC_FILE("G:/python-G/phd/photo/py/data/sim/mesh/lane512.mem"),
        .SX_FILE("G:/python-G/phd/photo/py/data/stage3/sx33.mem"),
        .SY_FILE("G:/python-G/phd/photo/py/data/stage3/sy33.mem")
    ) u_mesh (
        .clk(clk), .rst_n(rst_n), .start(start),
        .out_valid(mesh_valid), .out_data(mesh_data), .out_x(mesh_x), .out_y(mesh_y), .done(mesh_done)
    );
endmodule
