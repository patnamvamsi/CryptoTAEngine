"""Submit validations two at a time; append results to results.jsonl. Usage: run.py jobs.json"""
import json, os, sys, time, urllib.request
KEY = os.environ["KEY"]; BASE = "http://localhost:8001/validation"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results.jsonl")

def call(path="", body=None):
    req = urllib.request.Request(BASE + path, data=None if body is None else json.dumps(body).encode(),
                                 headers={"X-API-Key": KEY, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")

done = set()
if os.path.exists(OUT):
    done = {json.dumps(json.loads(l)["job"], sort_keys=True) for l in open(OUT)}
jobs = [j for j in json.load(open(sys.argv[1])) if json.dumps(j, sort_keys=True) not in done]
running = {}
while jobs or running:
    while jobs and len(running) < 2:
        j = jobs.pop(0); code, r = call("/run", j)
        if code == 202:
            running[r["validation_id"]] = j
        else:
            open(OUT, "a").write(json.dumps({"job": j, "error": code, "detail": r}) + "\n")
    time.sleep(15)
    for vid, j in list(running.items()):
        _, s = call(f"/{vid}/status")
        if s.get("status") in ("completed", "failed"):
            _, full = call(f"/{vid}") if s["status"] == "completed" else (0, {})
            gates = {g["gate"]: [g["status"], g.get("actual"), g.get("hard")] for g in full.get("gates", [])}
            b = full.get("benchmark") or {}
            rec = {"job": j, "id": vid, "status": s["status"], "error": s.get("error_message"),
                   "verdict": full.get("verdict"), "reason": full.get("verdict_reason"), "gates": gates,
                   "base": full.get("base_reference"), "bench": {k: b.get(k) for k in ("alpha_ann", "beta", "strategy_sharpe_ann", "bh_sharpe_ann", "strategy_total_return", "bh_total_return")}}
            open(OUT, "a").write(json.dumps(rec) + "\n")
            print(time.strftime("%H:%M"), j["strategy"], j["symbol"], j["exchange"], s["status"], full.get("verdict"), flush=True)
            del running[vid]
print("batch done")
