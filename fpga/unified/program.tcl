open_hw_manager
connect_hw_server
open_hw_target
set dev [lindex [get_hw_devices] 0]
current_hw_device $dev
refresh_hw_device -update_hw_probes false $dev
set_property PROGRAM.FILE "G:/python-G/phd/photo/fpga/unified/proj_board/unified_board.runs/impl_1/board_unified_top.bit" $dev
program_hw_devices $dev
puts "PROGRAM_DONE"
