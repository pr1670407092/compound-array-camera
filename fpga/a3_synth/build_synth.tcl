set root "G:/python-G/phd/photo/fpga/a3_synth"
set py "G:/python-G/phd/photo/py"
create_project -force a3_synth "$root/proj" -part xc7a200tfbg484-2

add_files -norecurse [list \
    "$py/rtl/log2_u64.v" \
    "$py/rtl/exp2_q16.v" \
    "$py/rtl/awb_stats.v" \
    "$py/rtl/awb_ctrl.v" \
    "$py/rtl/awb_gain.v" \
    "$py/rtl/ae_hist.v" \
    "$py/rtl/ae_ctrl_v2.v" \
    "$py/rtl/bayer_source.v" \
    "$py/rtl/uart_tx.v" \
    "$py/rtl/debounce_toggle.v" \
    "$py/rtl/a3_top.v" \
    "$root/a3_synth_top.v" \
]
add_files -fileset constrs_1 -norecurse "$root/a3_synth.xdc"
set_property top a3_synth_top [current_fileset]
update_compile_order -fileset sources_1

launch_runs synth_1 -jobs 4
wait_on_run synth_1
if {[get_property PROGRESS [get_runs synth_1]] ne "100%"} {
    puts "=== SYNTH_FAILED ==="
    exit 1
}
puts "=== SYNTH_OK ==="
launch_runs impl_1 -to_step route_design -jobs 4
wait_on_run impl_1
if {[get_property PROGRESS [get_runs impl_1]] ne "100%"} {
    puts "=== IMPL_FAILED ==="
    exit 1
}
open_run impl_1
write_bitstream -force "$root/a3_synth_top.bit"
report_utilization -file "$root/util.rpt"
report_timing_summary -file "$root/timing.rpt"
puts "=== A3_IMPL_OK BIT=$root/a3_synth_top.bit ==="
exit 0
