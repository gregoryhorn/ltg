"""Optional introspection and local metrics. No argument or result payloads."""
from contextlib import closing
import os
from pathlib import Path
import sqlite3

TOOLS = {name: dict(name=name, description=text, annotations={'readOnlyHint':True},
         inputSchema=dict(type='object', properties={}, additionalProperties=False))
         for name, text in [('gateway_status', 'List enabled tools without contacting providers.'),
                            ('gateway_usage', 'Summarize local calls, failures and latency over 30 days.')]}
GUIDES = {
    'gateway_status': dict(setup='No provider required.', example={}, result='Enabled tool names.', limits='Does not test provider readiness.'),
    'gateway_usage': dict(setup='Enable to start recording local metrics. Set `LTG_STATE` to a private directory to isolate clients.', example={},
        result='Per-tool counts, errors and mean milliseconds before this call.', limits='Shared by clients using the same directory. Records timestamps, names, durations and success only. Old records expire on writes.'),
}


def metrics(event=None):
    root = Path(os.getenv('LTG_STATE', Path.home() / '.local/state/ltg'))
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(sqlite3.connect(root / 'usage.db')) as db, db:
        db.row_factory = sqlite3.Row
        db.execute('CREATE TABLE IF NOT EXISTS calls(ts INTEGER, tool TEXT, ok INTEGER, ms REAL)')
        if event:
            db.execute('INSERT INTO calls VALUES(unixepoch(),?,?,?)', event)
            db.execute("DELETE FROM calls WHERE ts < unixepoch('now','-30 days')")
        else:
            return [dict(r) for r in db.execute("""SELECT tool, count(*) AS calls, sum(1-ok) AS failures,
                round(avg(ms),2) AS mean_ms FROM calls WHERE ts >= unixepoch('now','-30 days') GROUP BY tool""")]
