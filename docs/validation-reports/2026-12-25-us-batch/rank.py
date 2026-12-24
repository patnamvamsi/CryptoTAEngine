import json, sys, collections
rows = [json.loads(l) for l in open(sys.argv[1] if len(sys.argv) > 1 else "results.jsonl")]
ok = [r for r in rows if r.get("status") == "completed"]
bad = [r for r in rows if r.get("status") != "completed"]
def hard_fails(r): return [g for g, (s, a, h) in r["gates"].items() if h and s == "FAIL"]
def fmt(x, n=2):
    return "-" if x is None else f"{x:.{n}f}"
ok.sort(key=lambda r: (len(hard_fails(r)), -(r["bench"].get("strategy_sharpe_ann") or -9)))
print(f"{len(ok)} completed, {len(bad)} not run\n")
print("fails strategy              symbol venue      verdict       sharpe hold  alpha   exp   failed hard gates")
for r in ok:
    j, b, base = r["job"], r["bench"], r["base"] or {}
    pf = r["gates"].get("costs", [None, None])[1]
    wfa = r["gates"].get("wfa")
    print(f"{len(hard_fails(r)):>5} {j['strategy']:<22}{j['symbol']:<7}{j['exchange']:<11}{(r['verdict'] or ''):<13}"
          f"{fmt(b.get('strategy_sharpe_ann')):>6} {fmt(b.get('bh_sharpe_ann')):>5} {fmt(b.get('alpha_ann'),3):>6}  "
          f"{fmt(base.get('exposure')):>5}  {','.join(hard_fails(r))}")
print()
c = collections.Counter(g for r in ok for g in hard_fails(r)); print("hard-gate failure counts:", dict(c.most_common()))
for r in bad: print("NOT RUN", r["job"]["strategy"], r["job"]["symbol"], r["job"]["exchange"], r.get("error"), str(r.get("detail") or r.get("reason") or r.get("error"))[:160])
