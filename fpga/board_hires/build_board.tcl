set root "G:/python-G/phd/photo/fpga/board_hires"
set py "G:/python-G/phd/photo/py"
set proj "$root/proj"
create_project -force board_hires $proj -part xc7a200tfbg484-2
add_files -norecurse [list \
    "$py/rtl/bicubic_shift.v" \
    "$py/rtl/stitch_rowbuf_pp.v" \
    "$py/rtl/uart_tx.v" \
    "$py/rtl/debounce_toggle.v" \
    "$root/../hires_synth/hires_top.v" \
    "$root/board_hires_top.v" \
]
add_files -fileset constrs_1 -norecurse "G:/python-G/phd/photo/fpga/board_chain/chain_board.xdc"
set_property top board_hires_top [current_fileset]
update_compile_order -fileset sources_1
launch_runs synth_1 -jobs 4
wait_on_run synth_1
if {[get_property PROGRESS [get_runs synth_1]] ne "100%"} {
    puts "=== SYNTH_FAILED ==="
    exit 1
}
launch_runs impl_1 -to_step write_bitstream -jobs 4
wait_on_run impl_1
if {[get_property PROGRESS [get_runs impl_1]] ne "100%"} {
    puts "=== IMPL_FAILED ==="
    exit 1
}
open_run impl_1
report_utilization -file "$root/util.rpt"
report_timing_summary -file "$root/timing.rpt"
puts "=== BITSTREAM_OK ==="
puts "=== BIT: [glob $proj/board_hires.runs/impl_1/*.bit] ==="
exit 0
