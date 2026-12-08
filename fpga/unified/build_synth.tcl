set root "G:/python-G/phd/photo/fpga/unified"
set py "G:/python-G/phd/photo/py"
read_verilog [list \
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
    "$root/unified_top.v" \
    "$root/unified_synth_top.v" \
]
synth_design -top unified_synth_top -part xc7a200tfbg484-2 -mode out_of_context
create_clock -period 20.000 -name clk [get_ports clk]
report_utilization -file "$root/util.rpt"
report_timing_summary -file "$root/timing.rpt"
puts "=== UNIFIED_SYNTH_OK ==="
exit 0
