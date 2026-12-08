import json
import os
import sys

path, outdir = sys.argv[1], sys.argv[2]
os.makedirs(outdir, exist_ok=True)

idx = 0
for i, line in enumerate(open(path, encoding="utf-8")):
    d = json.loads(line)
    if d.get("type") != "result":
        continue
    payload = d.get("result", d.get("value", d.get("output")))
    fp = os.path.join(outdir, f"result_{idx}.json")
    with open(fp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print(idx, os.path.getsize(fp))
    idx += 1
