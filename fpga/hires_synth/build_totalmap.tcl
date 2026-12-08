set root "G:/python-G/phd/photo/fpga/hires_synth"
set py "G:/python-G/phd/photo/py"
read_verilog [list \
    "$py/rtl/mesh_bicubic_lane.v" \
    "$py/rtl/stitch_rowbuf_pp.v" \
    "$root/hires_totalmap_top.v" \
]
synth_design -top hires_totalmap_top -part xc7a200tfbg484-2 -mode out_of_context
create_clock -period 20.000 -name clk [get_ports clk]
opt_design
report_utilization -hierarchical -file "$root/totalmap_hier.rpt"
place_design
route_design
report_utilization -file "$root/totalmap_util.rpt"
report_timing_summary -file "$root/totalmap_timing.rpt"
puts "=== TOTALMAP_OK ==="
exit 0
