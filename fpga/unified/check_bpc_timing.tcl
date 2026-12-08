set root "G:/python-G/phd/photo"
read_verilog [list "$root/py/rtl/win3x3.v" "$root/py/rtl/bad_pixel_correct.v"]
synth_design -top bad_pixel_correct -part xc7a200tfbg484-2 \
    -generic W=512 -generic H=256 \
    -generic DEAD_FILE=$root/py/data/stage1/chain/CAL/deadL.mem
create_clock -period 20.000 [get_ports clk]
opt_design
place_design
route_design
report_utilization -file "$root/fpga/unified/bpc_ooc_util.rpt"
report_timing_summary -file "$root/fpga/unified/bpc_ooc_timing.rpt"
exit 0
