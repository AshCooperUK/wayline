"""UTC bandwidth buckets. Counter checkpoints and deltas commit together."""
import datetime as dt
import json
import sqlite3
from contextlib import closing


class History:
    def __init__(self, folder):
        self.path = folder / "traffic.sqlite"
        self.last = 0
        self.ready = False

    def record(self, apps, now):
        if self.ready and 0 <= now - self.last < 30:
            return
        hour = now // 3600
        with closing(sqlite3.connect(self.path, timeout=1)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS counters (name TEXT PRIMARY KEY, sandbox TEXT, sample TEXT)")
            db.execute("""CREATE TABLE IF NOT EXISTS traffic (
                        hour INTEGER, name TEXT, rx INTEGER, tx INTEGER, PRIMARY KEY(hour,name))""")
            for a in apps:
                if not a.get("stats"):
                    continue
                name, sandbox = a["name"], a["sandbox"]
                devices = a["stats"]["devices"]
                row = db.execute("SELECT sandbox,sample FROM counters WHERE name=?", (name,)).fetchone()
                old = json.loads(row[1]) if row and row[0] == sandbox else {}
                # Start new apps at zero rather than charging their previous uptime.
                delta = [0, 0]
                if row:
                    for dev, values in devices.items():
                        prev = old.get(dev, (0, 0))
                        for i, n in enumerate(values):
                            delta[i] += n - prev[i] if n >= prev[i] else n
                if not row or old != devices:
                    db.execute("INSERT OR REPLACE INTO counters VALUES(?,?,?)",
                               (name, sandbox, json.dumps(devices)))
                if any(delta):
                    db.execute("""INSERT INTO traffic VALUES(?,?,?,?) ON CONFLICT(hour,name)
                               DO UPDATE SET rx=rx+excluded.rx, tx=tx+excluded.tx""",
                               (hour, name, *delta))
            if not self.ready or self.last // 86400 != now // 86400:
                db.execute("DELETE FROM traffic WHERE hour < ?", (hour - 400 * 24,))
        self.last = now
        self.ready = True

    def series(self, period, name, now):
        if period not in ("day", "week", "month") or not isinstance(name, str):
            raise ValueError("Choose a valid period and application.")
        end = dt.datetime.fromtimestamp(now, dt.timezone.utc)
        length = {"day": 24, "week": 7, "month": 30}[period]
        width = 1 if period == "day" else 24
        first = int(end.timestamp()) // 3600 // width - length + 1
        values = [dict(time=(first+i)*width*3600, rx=0, tx=0) for i in range(length)]
        if self.ready:
            with closing(sqlite3.connect(self.path, timeout=2)) as db:
                for bucket, rx, tx in db.execute("""SELECT hour / ?, SUM(rx), SUM(tx) FROM traffic
                      WHERE hour >= ? AND hour <= ? AND (?='' OR name=?) GROUP BY 1""",
                      (width, first*width, now//3600, name, name)):
                    values[bucket-first].update(rx=rx, tx=tx)
        return values
