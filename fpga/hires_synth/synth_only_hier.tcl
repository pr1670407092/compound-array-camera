set root "G:/python-G/phd/photo/fpga/hires_synth"
set py "G:/python-G/phd/photo/py"
read_verilog [list \
    "$py/rtl/bicubic_shift.v" \
    "$py/rtl/mesh_bilinear_lane.v" \
    "$root/hires_kernels_top.v" \
]
synth_design -top hires_kernels_top -part xc7a200tfbg484-2 -mode out_of_context -flatten_hierarchy none
opt_design
report_utilization -hierarchical -file "$root/synth_hier.rpt"
puts "=== HIER_OK ==="
exit 0
