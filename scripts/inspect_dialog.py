import json, sys
sys.stdout.reconfigure(encoding="utf-8")

p = sys.argv[1]
data = json.load(open(p, encoding="utf-8"))
for m in data["messages"]:
    if m.get("type") != "message":
        continue
    s = m.get("forwarded_from") or m.get("from")
    fwd = "(fwd)" if m.get("forwarded_from") else "(direct)"
    t = m.get("text")
    if isinstance(t, list):
        t = "".join(x if isinstance(x, str) else x.get("text", "") for x in t)
    voice = m.get("media_type") or ""
    snippet = (t or "")[:80].replace("\n", " ")
    print(f'id={m["id"]} sender={s!r:30} {fwd:8} voice={voice} text={snippet!r}')
