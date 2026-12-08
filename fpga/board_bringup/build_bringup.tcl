set root "G:/python-G/phd/photo/fpga/board_bringup"
set proj "$root/proj"

puts "=== Vivado version: [version -short] ==="
create_project -force board_bringup $proj -part xc7a200tfbg484-2
add_files -norecurse "$root/top.v"
add_files -fileset constrs_1 -norecurse "$root/bringup.xdc"
set_property top top [current_fileset]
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
puts "=== IMPL_OK ==="

open_run impl_1
report_utilization -file "$root/util.rpt"
report_timing_summary -file "$root/timing.rpt"
puts "=== BITSTREAM: [glob $proj/board_bringup.runs/impl_1/*.bit] ==="
puts "=== FLOW_OK ==="
exit 0
