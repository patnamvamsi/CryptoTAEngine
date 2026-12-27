"""Build raw daily regular-hours bars for every US equity symbol into Parquet (read-only on market_data).

Same rules as the engine's loader (data/us_market.py raw_minutes_sql): 09:30-16:00 New York,
one source per session, h0d4r1 gap-fill sessions converted back to raw prices. Prices are RAW
(as traded); apply splits/dividends at read time with us_market.adjust_for_actions, as the engine does.
Extra columns: n (minutes with a bar), dollar_volume (sum of close x volume over the minutes).

Output: <out>/part-NNNNN.parquet (symbol, date, open, high, low, close, volume, dollar_volume, n),
one file per batch of symbols; <out>/done.txt lists finished symbols, so a rerun resumes.

Workers are spawned (not forked), so no process shares the parent's database connection.

Usage: python scripts/build_us_daily.py [--out DIR] [--workers 3] [--limit N] [--symbols A,B]

A rerun for symbols already in done.txt needs a fresh --out (or remove their part files).
"""
import argparse, multiprocessing, os, sys, time
from concurrent.futures import ProcessPoolExecutor, as_completed
_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(_root, "app")); sys.path.insert(0, os.path.join(_root, "../shared"))
import pandas as pd

BATCH_ROWS = 150_000_000     # minute rows per batch (catalog counts), so one batch is a few minutes
BATCH_MAX = 500


START, END = "1990-01-01", "2100-01-01"


def _sql(gap_fill_splits=()):
    from data import us_market as um
    return (f"SELECT lt::date AS date, first(open, time) AS open, max(high) AS high, min(low) AS low, "
            f"last(close, time) AS close, sum(volume) AS volume, sum(close * volume) AS dollar_volume, "
            f"count(*) AS n FROM ({um.raw_minutes_sql(gap_fill_splits)}) m GROUP BY 1 ORDER BY 1")


_engine = None


def _conn():
    global _engine
    if _engine is None:
        from sqlalchemy import create_engine
        from core.config import settings
        _engine = create_engine(settings.TIMESCALE_URL, pool_size=1, max_overflow=0)
    return _engine


def build_batch(symbols, out, idx):
    from sqlalchemy import text
    from data import us_market as um
    frames, t0 = [], time.time()
    with _conn().connect() as c:
        c.execute(text("SET max_parallel_workers_per_gather = 0")); c.execute(text("SET jit = off"))
        fetch = lambda q, params: c.execute(text(q), params).fetchall()
        for s in symbols:
            sql = text(_sql(um.gap_fill_adjusted_splits(fetch, s, START)))
            rows = c.execute(sql, {"symbol": s, "start": START, "end": END}).fetchall()
            if rows:
                f = pd.DataFrame(rows, columns=["date", "open", "high", "low", "close", "volume", "dollar_volume", "n"])
                f.insert(0, "symbol", s)
                frames.append(f)
    path = os.path.join(out, f"part-{idx:05d}.parquet")
    if frames:
        df = pd.concat(frames, ignore_index=True)
        for col in ("open", "high", "low", "close", "volume", "dollar_volume"):
            df[col] = pd.to_numeric(df[col], errors="coerce").astype("float64")
        df["n"] = df["n"].astype("int32"); df["date"] = pd.to_datetime(df["date"])
        df.to_parquet(path + ".tmp", index=False); os.replace(path + ".tmp", path)
    return idx, symbols, sum(len(f) for f in frames), time.time() - t0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(_root, "data", "us_daily"))
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--limit", type=int)
    ap.add_argument("--symbols")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    done_path = os.path.join(a.out, "done.txt")
    done = set(open(done_path).read().split()) if os.path.exists(done_path) else set()
    from sqlalchemy import create_engine, text
    from core.config import settings
    eng = create_engine(settings.TIMESCALE_URL)       # parent only; disposed before workers start
    with eng.connect() as c:
        cat = [(r[0], int(r[1])) for r in c.execute(text(
            "SELECT symbol, rows FROM us_symbol_catalog WHERE dataset = 'equity' ORDER BY rows DESC, symbol"))]
    eng.dispose()
    if a.symbols:
        want = set(a.symbols.split(","))
        cat = [x for x in cat if x[0] in want]
    todo = [x for x in cat if x[0] not in done][: a.limit]
    parts = [int(f[5:10]) for f in os.listdir(a.out) if f.startswith("part-") and f.endswith(".parquet")]
    nxt = max(parts, default=-1) + 1
    batches, cur, cur_rows = [], [], 0
    for sym, n in todo:
        if cur and (cur_rows + n > BATCH_ROWS or len(cur) >= BATCH_MAX):
            batches.append(cur); cur, cur_rows = [], 0
        cur.append(sym); cur_rows += n
    if cur:
        batches.append(cur)
    print(f"{len(todo)} symbols to build in {len(batches)} batches ({len(done)} done)", flush=True)
    t0, rows = time.time(), 0
    with ProcessPoolExecutor(a.workers, mp_context=multiprocessing.get_context("spawn")) as ex, open(done_path, "a") as dl:
        futs = [ex.submit(build_batch, b, a.out, nxt + i) for i, b in enumerate(batches)]
        for k, f in enumerate(as_completed(futs), 1):
            idx, symbols, n, dt = f.result()
            dl.write("\n".join(symbols) + "\n"); dl.flush()
            rows += n
            print(f"[{k}/{len(batches)}] part {idx} {symbols[0]}..{symbols[-1]} rows {n} {dt:.0f}s "
                  f"elapsed {(time.time() - t0) / 60:.1f} min total rows {rows}", flush=True)


if __name__ == "__main__":
    main()
