set root "G:/python-G/phd/photo/fpga/unified"
open_checkpoint "$root/proj_board_cal/unified_board_cal.runs/impl_1/board_unified_cal_top_routed.dcp"
report_ram_utilization -file "$root/cal_ram.rpt"
report_utilization -hierarchical -file "$root/cal_util_hier.rpt"
exit 0
