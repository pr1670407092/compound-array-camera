set root "G:/python-G/phd/photo"
read_verilog [list "$root/py/rtl/win3x3.v" "$root/py/rtl/bad_pixel_correct.v"]
synth_design -top bad_pixel_correct -part xc7a200tfbg484-2 \
    -generic W=512 -generic H=256 \
    -generic DEAD_FILE=G:/python-G/phd/photo/py/data/stage1/chain/CAL/deadL.mem
report_utilization -file "$root/fpga/unified/bpc_synth_util.rpt"
exit 0
