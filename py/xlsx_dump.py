import sys
from openpyxl import load_workbook

path = sys.argv[1]
wb = load_workbook(path, data_only=True, read_only=True)
print("sheets:", wb.sheetnames)

for ws in wb.worksheets:
    print(f"=== {ws.title} ({ws.max_row}x{ws.max_column}) ===")
    for row in ws.iter_rows(values_only=True):
        cells = ["" if c is None else str(c) for c in row]
        line = "\t".join(cells)
        if "ddr" in line.lower():
            print(line)
