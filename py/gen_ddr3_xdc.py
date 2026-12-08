import sys
from openpyxl import load_workbook

path, out = sys.argv[1], sys.argv[2]
wb = load_workbook(path, data_only=True, read_only=True)
ws = wb.worksheets[0]

vec_single = {"ddr3_cke", "ddr3_cs_n", "ddr3_odt"}
lines = [
    "# DDR3 pin constraints, generated from ALIENTEK DaVinci Pro IO allocation table",
    "# Device: XC7A200T-2FBG484",
    "",
]
n = 0
for row in ws.iter_rows(values_only=True):
    cells = ["" if c is None else str(c) for c in row]
    if len(cells) < 3:
        continue
    name, pin = cells[0].strip(), cells[2].strip()
    if not name.lower().startswith("ddr3_") or not pin:
        continue
    port = name + "[0]" if name in vec_single else name
    lines.append(
        f"set_property -dict {{PACKAGE_PIN {pin} IOSTANDARD SSTL135}} [get_ports {{{port}}}]"
    )
    n += 1

with open(out, "w", encoding="utf-8") as f:
    f.write("\n".join(lines) + "\n")
print("written", out, "pins:", n)
