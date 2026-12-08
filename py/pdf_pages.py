import sys
from pypdf import PdfReader

pdf, out = sys.argv[1], sys.argv[2]
start, end = int(sys.argv[3]), int(sys.argv[4])
r = PdfReader(pdf)
with open(out, "w", encoding="utf-8") as f:
    for i in range(start - 1, min(end, len(r.pages))):
        try:
            t = r.pages[i].extract_text() or ""
        except Exception as e:
            t = f"[extract error: {e}]"
        f.write(f"\n===== PAGE {i + 1} =====\n{t}")
print("written", out)
