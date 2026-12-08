import sys
from pypdf import PdfReader

pdf = sys.argv[1]
r = PdfReader(pdf)
print("pages:", len(r.pages))


def walk(items, depth=0):
    if isinstance(items, list):
        for it in items:
            walk(it, depth)
        return
    title = None
    try:
        title = items.title
    except Exception:
        pass
    if title is None:
        return
    try:
        page = r.get_destination_page_number(items) + 1
    except Exception:
        page = "?"
    print("  " * depth + f"- {title}  (p.{page})")


try:
    walk(r.outline)
except Exception as e:
    print("outline error:", e)
