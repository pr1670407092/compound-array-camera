import sys
from openpyxl import load_workbook

path, out = sys.argv[1], sys.argv[2]
wb = load_workbook(path, data_only=True, read_only=True)
with open(out, "w", encoding="utf-8") as f:
    for ws in wb.worksheets:
        f.write(f"=== SHEET: {ws.title} ===\n")
        for row in ws.iter_rows(values_only=True):
            cells = ["" if c is None else str(c) for c in row]
            f.write("\t".join(cells).rstrip() + "\n")
print("written", out)
