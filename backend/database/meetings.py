from contextlib import contextmanager, closing
import json
import os
from pathlib import Path
import sqlite3
from backend.services.alignment import structured

STORAGE = Path(os.environ.get("MEETING_STORAGE", Path(__file__).resolve().parents[2] / "storage"))


@contextmanager
def connect():
    STORAGE.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(STORAGE / "meetings.sqlite3", timeout=10)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("""CREATE TABLE IF NOT EXISTS meetings (
            id TEXT PRIMARY KEY, title TEXT NOT NULL, created TEXT NOT NULL,
            duration REAL NOT NULL, content TEXT NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS tasks (
            meeting TEXT NOT NULL, segment INTEGER NOT NULL, done INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(meeting, segment))""")
        yield db


def save(meeting, actions):
    with connect() as db:
        db.execute("INSERT INTO meetings VALUES (?,?,?,?,?)", (
            meeting["id"], meeting["title"], meeting["created"], meeting["duration"],
            json.dumps(meeting, ensure_ascii=False)))
        db.executemany("INSERT INTO tasks(meeting,segment) VALUES (?,?)",
                       [(meeting["id"], a["segment_id"]) for a in actions])


def listing():
    with connect() as db:
        return [dict(row) for row in db.execute(
            "SELECT id,title,created,duration FROM meetings ORDER BY created DESC")]


def get(meeting_id):
    with connect() as db:
        row = db.execute("SELECT content FROM meetings WHERE id=?", (meeting_id,)).fetchone()
        if not row:
            return None
        meeting = json.loads(row["content"])
        meeting["meeting_id"] = meeting_id
        meeting["segments"] = [structured(s) for s in meeting["segments"]]
        segments = {s["segment_id"]: s for s in meeting["segments"]}
        meeting["tasks"] = [dict(segments[r["segment"]], done=bool(r["done"])) for r in
                            db.execute("SELECT segment,done FROM tasks WHERE meeting=? ORDER BY segment", (meeting_id,))]
        return meeting


def set_done(meeting_id, segment, done):
    with connect() as db:
        return db.execute("UPDATE tasks SET done=? WHERE meeting=? AND segment=?",
                          (done, meeting_id, segment)).rowcount > 0


def edit(meeting_id, segment_id, changes):
    from backend.services.summarization import summarize
    from backend.services.action_extraction import extract
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT content FROM meetings WHERE id=?", (meeting_id,)).fetchone()
        if not row:
            return False
        meeting = json.loads(row["content"])
        segments = [structured(s) for s in meeting["segments"]]
        target = next((s for s in segments if s["id"] == segment_id), None)
        if target is None:
            return False
        target.update(changes)
        meeting["segments"] = [structured(s) for s in segments]
        meeting["summary"] = summarize(meeting["segments"])
        db.execute("UPDATE meetings SET content=? WHERE id=?", (json.dumps(meeting, ensure_ascii=False), meeting_id))
        ids = {s["id"] for s in extract(meeting["segments"])}
        for (sid,) in db.execute("SELECT segment FROM tasks WHERE meeting=?", (meeting_id,)).fetchall():
            if sid not in ids:
                db.execute("DELETE FROM tasks WHERE meeting=? AND segment=?", (meeting_id, sid))
        db.executemany("INSERT OR IGNORE INTO tasks(meeting,segment) VALUES (?,?)", [(meeting_id, sid) for sid in ids])
    return True


def delete(meeting_id):
    with connect() as db:
        db.execute("DELETE FROM tasks WHERE meeting=?", (meeting_id,))
        db.execute("DELETE FROM meetings WHERE id=?", (meeting_id,))
