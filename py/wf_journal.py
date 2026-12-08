import json
import sys

path = sys.argv[1]
first_keys = None
for i, line in enumerate(open(path, encoding="utf-8")):
    try:
        d = json.loads(line)
    except Exception as e:
        print(i, "parse error:", e)
        continue
    if first_keys is None and isinstance(d, dict):
        first_keys = sorted(d.keys())
        print("keys:", first_keys)
    t = d.get("type", "")
    label = d.get("label") or d.get("agentLabel") or d.get("agent") or ""
    payload = d.get("result", d.get("value", d.get("output", "")))
    size = len(json.dumps(payload, ensure_ascii=False))
    print(i, t, label, size)
