set root "G:/python-G/phd/photo/fpga/board_chain"
set py "G:/python-G/phd/photo/py"
set proj "$root/proj"

puts "=== Vivado version: [version -short] ==="
create_project -force board_chain $proj -part xc7a200tfbg484-2
add_files -norecurse [list \
    "$py/rtl/win3x3.v" \
    "$py/rtl/bad_pixel_correct.v" \
    "$py/rtl/column_nuc.v" \
    "$py/rtl/vignette_correct.v" \
    "$py/rtl/photometric_correct.v" \
    "$py/rtl/sim_exposure.v" \
    "$py/rtl/bram_source.v" \
    "$py/rtl/stitch_rowbuf.v" \
    "$py/rtl/ae_stats.v" \
    "$py/rtl/ae_ctrl.v" \
    "$py/rtl/chain_top.v" \
    "$py/rtl/uart_tx.v" \
    "$py/rtl/debounce_toggle.v" \
    "$py/rtl/board_top.v" \
]
add_files -fileset constrs_1 -norecurse "$root/chain_board.xdc"
set_property top board_top [current_fileset]
update_compile_order -fileset sources_1

launch_runs synth_1 -jobs 4
wait_on_run synth_1
if {[get_property PROGRESS [get_runs synth_1]] ne "100%"} {
    puts "=== SYNTH_FAILED ==="
    exit 1
}
puts "=== SYNTH_OK ==="

launch_runs impl_1 -to_step write_bitstream -jobs 4
wait_on_run impl_1
if {[get_property PROGRESS [get_runs impl_1]] ne "100%"} {
    puts "=== IMPL_FAILED ==="
    exit 1
}
puts "=== BITSTREAM_OK ==="

open_run impl_1
report_utilization -file "$root/util.rpt"
report_timing_summary -file "$root/timing.rpt"
puts "=== BIT: [glob $proj/board_chain.runs/impl_1/*.bit] ==="
exit 0
