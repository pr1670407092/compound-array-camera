set root "G:/python-G/phd/photo/fpga/unified"
set py "G:/python-G/phd/photo/py"
set proj "$root/proj_board_cal"
create_project -force unified_board_cal $proj -part xc7a200tfbg484-2
add_files -norecurse [list \
    "$py/rtl/win3x3.v" \
    "$py/rtl/bad_pixel_correct.v" \
    "$py/rtl/column_nuc.v" \
    "$py/rtl/vignette_correct.v" \
    "$py/rtl/photometric_correct.v" \
    "$py/rtl/sim_exposure.v" \
    "$py/rtl/bayer_source.v" \
    "$py/rtl/awb_stats.v" \
    "$py/rtl/log2_u64.v" \
    "$py/rtl/exp2_q16.v" \
    "$py/rtl/awb_ctrl.v" \
    "$py/rtl/awb_gain.v" \
    "$py/rtl/ae_hist.v" \
    "$py/rtl/ae_ctrl.v" \
    "$py/rtl/ae_ctrl_m1.v" \
    "$py/rtl/ae_ctrl_v2.v" \
    "$py/rtl/af_fv.v" \
    "$py/rtl/af_luma2x2.v" \
    "$py/rtl/stats_fifo.v" \
    "$py/rtl/stitch_rowbuf_pp.v" \
    "$py/rtl/uart_tx.v" \
    "$root/unified_top.v" \
    "$root/board_unified_top.v" \
    "$root/board_unified_cal_top.v" \
]
add_files -fileset constrs_1 -norecurse "G:/python-G/phd/photo/fpga/board_chain/chain_board.xdc"
set_property top board_unified_cal_top [current_fileset]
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
report_utilization -file "$root/cal_util.rpt"
report_timing_summary -file "$root/cal_timing.rpt"
puts "=== UNIFIED_CAL_BOARD_OK ==="
puts "=== BIT: [glob $proj/unified_board_cal.runs/impl_1/*.bit] ==="
exit 0
