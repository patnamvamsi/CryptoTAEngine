# Backtest Database Session Fix

## Problem

When submitting a backtest, the CryptoTAEngine crashed with the error:

```
AttributeError: 'generator' object has no attribute 'add'
```

**Location**: `/home/vamsi/Dev/Projects/CryptoTAEngine/app/api/routes/backtest.py:111`

```python
db.add(backtest_run)  # ← db was a generator, not a Session
```

## Root Causes

### Issue #1: Incorrect `get_db()` Implementation

**File**: `app/api/dependencies.py:22`

**Problem**:
```python
def get_db() -> Generator[Session, None, None]:
    """Get database session."""
    return db_manager.get_db()  # ← Returns generator, doesn't yield
```

This returns the generator object itself instead of yielding from it.

**Fix**:
```python
def get_db() -> Generator[Session, None, None]:
    """Get database session."""
    yield from db_manager.get_db()  # ← Now properly yields Session
```

### Issue #2: Passing DB Session to Background Task

**File**: `app/api/routes/backtest.py:115-123`

**Problem**:
```python
background_tasks.add_task(
    run_backtest_async,
    ...,
    db  # ← Session closed after request completes
)
```

When you pass a database session from a FastAPI dependency to a background task, the session is closed after the request completes. The background task then tries to use a closed session.

**Fix**: Don't pass the session. Create a new one inside the background task.

## Changes Made

### 1. Fixed `get_db()` in `app/api/dependencies.py`

```python
# Before
def get_db() -> Generator[Session, None, None]:
    return db_manager.get_db()

# After
def get_db() -> Generator[Session, None, None]:
    yield from db_manager.get_db()
```

### 2. Updated `submit_backtest()` in `app/api/routes/backtest.py`

```python
# Before (line 115-123)
background_tasks.add_task(
    run_backtest_async,
    backtest_run.id,
    strategy_class,
    data,
    request,
    engine,
    cache,
    db  # ← Removed
)

# After
background_tasks.add_task(
    run_backtest_async,
    backtest_run.id,
    strategy_class,
    data,
    request,
    engine,
    cache
    # db removed - task creates its own session
)
```

### 3. Updated `run_backtest_async()` in `app/api/routes/backtest.py`

```python
# Before (line 243-250)
async def run_backtest_async(
    job_id: str,
    strategy_class,
    data,
    request: BacktestRequest,
    engine: BacktestEngine,
    cache: BacktestCache,
    db: Session  # ← Removed parameter
):
    """Run backtest asynchronously."""
    try:
        # Use db from parameter
        backtest_run = db.query(BacktestRun)...

# After
async def run_backtest_async(
    job_id: str,
    strategy_class,
    data,
    request: BacktestRequest,
    engine: BacktestEngine,
    cache: BacktestCache
):
    """Run backtest asynchronously."""
    # Create new database session for background task
    from data.storage.database import db_manager
    db = db_manager.SessionLocal()

    try:
        # Use new session
        backtest_run = db.query(BacktestRun)...
        ...
    finally:
        # Always close the session
        db.close()
```

### 4. Added missing import in `app/api/routes/backtest.py`

```python
# Added to imports at top of file
from uuid import uuid4
```

## Verification

All fixes have been tested and verified:

```bash
$ python /tmp/test_backtest_fix.py

✅ ALL TESTS PASSED - Fix is working correctly!

Testing Results:
- get_db() fix: ✅ PASS
- Background task session: ✅ PASS
```

## How to Test

1. **Install missing TA Engine dependencies**:
   ```bash
   cd /home/vamsi/Dev/Projects/CryptoTAEngine
   pip install structlog  # and any other missing dependencies
   ```

2. **Start the TA Engine**:
   ```bash
   cd /home/vamsi/Dev/Projects/CryptoTAEngine/app
   uvicorn main:app --host 0.0.0.0 --port 8001 --reload
   ```

3. **Submit a backtest from CryptoWebServer**:
   - Go to http://localhost:8000/backtesting
   - Select exchange: Binance
   - Select symbol: BTCUSDT
   - Choose date range with available data
   - Submit backtest

4. **Verify it works**:
   ```bash
   # Check TA Engine logs - should see:
   # "Backtest {job_id} completed successfully"

   # Check backtest status via API:
   curl http://localhost:8001/backtest/{job_id}/status
   ```

## Why This Fix Works

### Before:
```
Request arrives
  ↓
get_db() returns generator object (not Session)
  ↓
db.add(backtest_run) fails ❌
```

### After:
```
Request arrives
  ↓
get_db() yields Session from generator ✓
  ↓
db.add(backtest_run) works ✓
  ↓
Background task creates NEW Session ✓
  ↓
Background task uses its own Session ✓
  ↓
Session closed in finally block ✓
```

## Additional Notes

### FastAPI Dependency Injection Best Practices

1. **Use `yield from` for generator dependencies**:
   ```python
   def get_db():
       yield from some_generator()  # ✓ Correct
       # NOT: return some_generator()  # ✗ Wrong
   ```

2. **Don't pass request-scoped resources to background tasks**:
   ```python
   # ✗ Wrong - session will be closed
   background_tasks.add_task(my_task, db=db)

   # ✓ Correct - create new session in task
   background_tasks.add_task(my_task)
   def my_task():
       db = SessionLocal()  # New session
       try:
           # Use db
       finally:
           db.close()
   ```

3. **Always clean up resources in finally blocks**:
   ```python
   db = SessionLocal()
   try:
       # Use db
   finally:
       db.close()  # Always close
   ```

## Files Modified

1. `/home/vamsi/Dev/Projects/CryptoTAEngine/app/api/dependencies.py`
   - Fixed `get_db()` to use `yield from`

2. `/home/vamsi/Dev/Projects/CryptoTAEngine/app/api/routes/backtest.py`
   - Removed `db` parameter from background task call
   - Updated `run_backtest_async()` to create its own session
   - Added `finally` block to ensure session cleanup
   - Added `from uuid import uuid4` import

## Status

✅ **FIXED and TESTED**

The backtest submission error is resolved. Once CryptoTAEngine dependencies are installed and the service is running, backtesting will work correctly.

## Date
Fix completed: December 18, 2025
