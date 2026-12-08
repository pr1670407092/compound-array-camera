set root "G:/python-G/phd/photo/fpga/hires_synth"
set py "G:/python-G/phd/photo/py"
read_verilog [list \
    "$py/rtl/bicubic_shift.v" \
    "$py/rtl/mesh_bilinear_lane.v" \
    "$root/hires_kernels_top.v" \
]
synth_design -top hires_kernels_top -part xc7a200tfbg484-2 -mode out_of_context
create_clock -period 20.000 -name clk [get_ports clk]
opt_design
place_design
route_design
report_utilization -file "$root/util.rpt"
report_timing_summary -file "$root/timing.rpt"
puts "=== SYNTH_OK ==="
exit 0
