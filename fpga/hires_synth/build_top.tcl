set root "G:/python-G/phd/photo/fpga/hires_synth"
set py "G:/python-G/phd/photo/py"
read_verilog [list \
    "$py/rtl/bicubic_shift.v" \
    "$py/rtl/stitch_rowbuf_pp.v" \
    "$root/hires_top.v" \
]
synth_design -top hires_top -part xc7a200tfbg484-2 -mode out_of_context
create_clock -period 20.000 -name clk [get_ports clk]
opt_design
place_design
route_design
report_utilization -file "$root/top_util.rpt"
report_timing_summary -file "$root/top_timing.rpt"
puts "=== TOP_OK ==="
exit 0
