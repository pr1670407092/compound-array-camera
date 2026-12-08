set root "G:/python-G/phd/photo/fpga/smoke_artix7"
set proj "$root/proj"

puts "=== Vivado version: [version -short] ==="
create_project -force smoke_artix7 $proj -part xc7a200tfbg484-2
add_files -norecurse "$root/top.v"
set_property top top [current_fileset]
update_compile_order -fileset sources_1

puts "=== PART: [get_property PART [current_project]] ==="
launch_runs synth_1 -jobs 4
wait_on_run synth_1

set prog [get_property PROGRESS [get_runs synth_1]]
set stat [get_property STATUS [get_runs synth_1]]
puts "=== SYNTH PROGRESS: $prog STATUS: $stat ==="

if {$prog ne "100%"} {
    exit 1
}
puts "=== SYNTH_OK ==="
exit 0
