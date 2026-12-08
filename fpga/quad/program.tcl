open_hw_manager
connect_hw_server
open_hw_target
set dev [lindex [get_hw_devices xc7a200t*] 0]
if {$dev eq ""} {
    set dev [lindex [get_hw_devices] 0]
}
if {$dev eq ""} {
    error "no JTAG device found"
}
puts "PROGRAM_DEV $dev"
current_hw_device $dev
refresh_hw_device -update_hw_probes false $dev
set_property PROGRAM.FILE "G:/python-G/phd/photo/fpga/quad/proj_board/quad_board.runs/impl_1/board_quad_top.bit" $dev
program_hw_devices $dev
puts "PROGRAM_DONE"
