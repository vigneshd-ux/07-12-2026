import json
import os
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

DB_PATH = Path(os.environ.get("AUDIT_DB_PATH", "/tmp/risk_classification_audit.db"))
MAX_TOKENS_PER_RUN = int(os.environ.get("MAX_TOKENS_PER_RUN", "1000"))
MAX_STEPS_PER_RUN = int(os.environ.get("MAX_STEPS_PER_RUN", "15"))
MAX_RUNS_PER_USER_PER_HOUR = int(os.environ.get("MAX_RUNS_PER_USER_PER_HOUR", "5"))
COST_PER_1K_TOKENS = float(os.environ.get("COST_PER_1K_TOKENS", "0.002"))
DAILY_COST_ALERT_USD = float(os.environ.get("DAILY_COST_ALERT_USD", "0.005"))
EMAIL_RE = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)
PHONE_RE = re.compile(r"(?<!\w)(?:\+?\d[\d .()\-]{7,}\d)(?!\w)")


class RateLimitExceeded(Exception):
    """The user has started too many runs in the rolling hour."""


class BudgetExceeded(Exception):
    """A run exhausted its token or step budget."""


class RunCancelled(Exception):
    """A run was stopped by the kill switch."""


def mask_pii(value):
    if isinstance(value, dict):
        return {str(k): mask_pii(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [mask_pii(v) for v in value]
    if isinstance(value, str):
        value = EMAIL_RE.sub("[REDACTED_EMAIL]", value)
        return PHONE_RE.sub("[REDACTED_PHONE]", value)
    return value


def _serialize(value):
    if value is None:
        return None
    return json.dumps(mask_pii(value), ensure_ascii=False, sort_keys=True, default=str)


def create_tables():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS agent_steps (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id TEXT NOT NULL,
            timestamp TEXT NOT NULL,
            step TEXT NOT NULL,
            thought TEXT,
            action TEXT,
            action_input TEXT,
            observation TEXT,
            tokens INTEGER,
            status TEXT NOT NULL
        )""")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_agent_steps_run_order ON agent_steps(run_id, id)")
        conn.execute("""CREATE TABLE IF NOT EXISTS usage_runs (
            run_id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            started_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            tokens INTEGER NOT NULL DEFAULT 0,
            steps INTEGER NOT NULL DEFAULT 0,
            cost_usd REAL NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'running'
        )""")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_usage_user_started ON usage_runs(user_id, started_at)")
        conn.execute("""CREATE TABLE IF NOT EXISTS daily_cost_alerts (
            alert_date TEXT PRIMARY KEY,
            triggered_at TEXT NOT NULL,
            total_cost_usd REAL NOT NULL
        )""")


def ensure_run(run_id, user_id="demo-user"):
    create_tables()
    now = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    with sqlite3.connect(DB_PATH) as conn:
        row = conn.execute("SELECT user_id, status FROM usage_runs WHERE run_id = ?", (run_id,)).fetchone()
    if row:
        return {"run_id": run_id, "user_id": row[0], "status": row[1]}
    return start_run(user_id, run_id)


def start_run(user_id, run_id):
    """Create a run, enforcing the rolling per-user hourly quota."""
    create_tables()
    now = datetime.now(timezone.utc)
    now_text = now.isoformat(timespec="milliseconds")
    cutoff = (now - timedelta(hours=1)).isoformat(timespec="milliseconds")
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute("SELECT run_id FROM usage_runs WHERE run_id = ?", (run_id,)).fetchone()
        if existing:
            raise ValueError(f"Run {run_id} already exists")
        count = conn.execute(
            "SELECT COUNT(*) FROM usage_runs WHERE user_id = ? AND started_at >= ?",
            (user_id, cutoff),
        ).fetchone()[0]
        if count >= MAX_RUNS_PER_USER_PER_HOUR:
            raise RateLimitExceeded(
                f"Hourly run limit exceeded: maximum {MAX_RUNS_PER_USER_PER_HOUR} runs per user per hour"
            )
        conn.execute(
            "INSERT INTO usage_runs(run_id, user_id, started_at, updated_at) VALUES (?, ?, ?, ?)",
            (run_id, user_id, now_text, now_text),
        )
    return {"run_id": run_id, "user_id": user_id, "status": "running"}


def check_run_budget(run_id, next_tokens=0):
    """Stop before an action that would exceed its run's token or step budget."""
    if int(next_tokens) < 0:
        raise ValueError("tokens must be non-negative")
    ensure_run(run_id)
    budget_error = None
    with sqlite3.connect(DB_PATH) as conn:
        row = conn.execute(
            "SELECT tokens, steps, status FROM usage_runs WHERE run_id = ?", (run_id,)
        ).fetchone()
        if row is None:
            raise ValueError(f"Unknown run: {run_id}")
        tokens, steps, status = row
        if status == "cancelled":
            raise RunCancelled("Run cancelled by kill switch")
        if status == "budget_exceeded":
            raise BudgetExceeded("Run budget exceeded")
        if status != "running":
            raise BudgetExceeded(f"Run is not active (status={status})")
        if steps >= MAX_STEPS_PER_RUN or tokens + int(next_tokens) > MAX_TOKENS_PER_RUN:
            conn.execute(
                "UPDATE usage_runs SET status = 'budget_exceeded', updated_at = ? WHERE run_id = ?",
                (datetime.now(timezone.utc).isoformat(timespec="milliseconds"), run_id),
            )
            budget_error = "Run token or step budget exceeded"
    if budget_error:
        raise BudgetExceeded(budget_error)
    return {"steps": steps, "tokens": tokens}


def log_step(run_id, step, thought, action, action_input, observation, tokens=0, status="success"):
    create_tables()
    ensure_run(run_id)
    token_count = int(tokens)
    timestamp = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    cost = token_count * COST_PER_1K_TOKENS / 1000
    alert_total = None
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("BEGIN IMMEDIATE")
        cursor = conn.execute(
            """INSERT INTO agent_steps
               (run_id, timestamp, step, thought, action, action_input, observation, tokens, status)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (run_id, timestamp, str(step), _serialize(thought), _serialize(action),
             _serialize(action_input), _serialize(observation), token_count, str(status)),
        )
        conn.execute(
            """UPDATE usage_runs SET tokens = tokens + ?, steps = steps + 1,
               cost_usd = cost_usd + ?, updated_at = ? WHERE run_id = ?""",
            (token_count, cost, timestamp, run_id),
        )
        day = datetime.now(timezone.utc).date().isoformat()
        day_start = f"{day}T00:00:00"
        total = conn.execute(
            "SELECT COALESCE(SUM(cost_usd), 0) FROM usage_runs WHERE updated_at >= ?",
            (day_start,),
        ).fetchone()[0]
        alert_exists = conn.execute(
            "SELECT 1 FROM daily_cost_alerts WHERE alert_date = ?", (day,)
        ).fetchone()
        if total >= DAILY_COST_ALERT_USD and not alert_exists:
            conn.execute(
                "INSERT INTO daily_cost_alerts(alert_date, triggered_at, total_cost_usd) VALUES (?, ?, ?)",
                (day, timestamp, total),
            )
            alert_total = total
        step_id = cursor.lastrowid
    if alert_total is not None:
        print(f"[DAILY COST ALERT] UTC total ${alert_total:.6f} reached threshold ${DAILY_COST_ALERT_USD:.6f}")
    return step_id


def mark_run_complete(run_id):
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            "UPDATE usage_runs SET status = 'completed', updated_at = ? WHERE run_id = ? AND status = 'running'",
            (datetime.now(timezone.utc).isoformat(timespec="milliseconds"), run_id),
        )


def cancel_run(run_id):
    with sqlite3.connect(DB_PATH) as conn:
        cursor = conn.execute(
            "UPDATE usage_runs SET status = 'cancelled', updated_at = ? WHERE run_id = ? AND status = 'running'",
            (datetime.now(timezone.utc).isoformat(timespec="milliseconds"), run_id),
        )
        return cursor.rowcount > 0


def list_run_steps(run_id):
    create_tables()
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """SELECT run_id, timestamp, step, thought, action, action_input,
                      observation, tokens, status
               FROM agent_steps WHERE run_id = ? ORDER BY id""",
            (run_id,),
        ).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        for field in ("thought", "action", "action_input", "observation"):
            item[field] = json.loads(item[field]) if item[field] is not None else None
        result.append(item)
    return result


def get_usage(user_id=None):
    create_tables()
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        if user_id is None:
            rows = conn.execute(
                "SELECT run_id, user_id, started_at, tokens, steps, cost_usd, status FROM usage_runs ORDER BY started_at"
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT run_id, user_id, started_at, tokens, steps, cost_usd, status FROM usage_runs WHERE user_id = ? ORDER BY started_at",
                (user_id,),
            ).fetchall()
    runs = [dict(row) for row in rows]
    grouped = {}
    for run in runs:
        summary = grouped.setdefault(run["user_id"], {"user_id": run["user_id"], "runs": 0, "tokens": 0, "steps": 0, "cost_usd": 0.0})
        summary["runs"] += 1
        summary["tokens"] += run["tokens"]
        summary["steps"] += run["steps"]
        summary["cost_usd"] += run["cost_usd"]
    users = list(grouped.values())
    return {"users": users, "runs": runs, "total_cost_usd": sum(run["cost_usd"] for run in runs)}
