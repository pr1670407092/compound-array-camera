import json
import os
import sys

path, outdir = sys.argv[1], sys.argv[2]
with open(path, encoding="utf-8") as f:
    data = json.load(f)

res = data.get("result", data)
if isinstance(res, str):
    res = json.loads(res)

os.makedirs(outdir, exist_ok=True)
for k, v in res.items():
    fp = os.path.join(outdir, k + ".json")
    with open(fp, "w", encoding="utf-8") as f:
        json.dump(v, f, ensure_ascii=False, indent=2)
    print(k, os.path.getsize(fp))
