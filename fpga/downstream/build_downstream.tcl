set root "G:/python-G/phd/photo/fpga/downstream"
set py "G:/python-G/phd/photo/py"
set proj "$root/proj_downstream"
create_project -force downstream_board $proj -part xc7a200tfbg484-2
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
    "$py/rtl/af_fv.v" \
    "$py/rtl/af_luma2x2.v" \
    "$py/rtl/stats_fifo.v" \
    "$py/rtl/stitch_rowbuf_pp.v" \
    "$py/rtl/vertical_stitch_pp.v" \
    "$py/rtl/uart_tx.v" \
    "$py/rtl/quad_lane.v" \
    "$py/rtl/quad_top.v" \
    "$py/rtl/ds_downsample2.v" \
    "$py/rtl/ds_bg_iir.v" \
    "$py/rtl/ds_matched5.v" \
    "$py/rtl/ds_ccl.v" \
    "$py/rtl/ds_roi_pack.v" \
    "$py/rtl/downstream_top.v" \
    "$root/board_downstream_top.v" \
]
add_files -fileset constrs_1 -norecurse "G:/python-G/phd/photo/fpga/board_chain/chain_board.xdc"
set_property top board_downstream_top [current_fileset]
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
report_utilization -file "$root/board_util.rpt"
report_timing_summary -file "$root/board_timing.rpt"
puts "=== DOWNSTREAM_BOARD_OK ==="
puts "=== BIT: [glob $proj/downstream_board.runs/impl_1/*.bit] ==="
exit 0
