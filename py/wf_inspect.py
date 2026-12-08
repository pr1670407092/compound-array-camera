import json
import sys

path = sys.argv[1]
with open(path, encoding="utf-8") as f:
    data = json.load(f)

if isinstance(data, dict):
    for k, v in data.items():
        s = json.dumps(v, ensure_ascii=False)
        print(f"{k}\t{len(s)}")
else:
    print(type(data).__name__, len(data))
