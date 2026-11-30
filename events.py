"""Passage journal and aggregate statistics."""
from fastapi import FastAPI
from pydantic import BaseModel
from storage import connect, ensure_schema, now

app = FastAPI(title="Events node")


@app.on_event("startup")
def startup():
    ensure_schema()


class Event(BaseModel):
    camera_id: str
    person_id: str | None = None
    similarity_percent: float = 0.0
    recognition_result: str
    access: str
    reason: str
    turnstile_state: str
    elapsed_ms: float


@app.get("/health")
def health():
    return {"ok": True}


@app.post("/events", status_code=201)
def record(event: Event):
    with connect() as db:
        cur = db.execute("INSERT INTO passage_events(timestamp,camera_id,person_id,similarity_percent,recognition_result,access,reason,turnstile_state,elapsed_ms) VALUES (?,?,?,?,?,?,?,?,?)",
                         (now(), event.camera_id, event.person_id, event.similarity_percent,
                          event.recognition_result, event.access, event.reason,
                          event.turnstile_state, event.elapsed_ms))
        return {"id": cur.lastrowid}


@app.get("/events")
def list_events(limit: int = 50):
    with connect() as db:
        rows = db.execute("SELECT e.*,p.full_name FROM passage_events e LEFT JOIN people p ON p.id=e.person_id ORDER BY e.id DESC LIMIT ?",
                          (min(max(limit, 1), 500),)).fetchall()
    return [dict(row) for row in rows]


@app.get("/stats")
def stats():
    with connect() as db:
        rows = db.execute("SELECT access,COUNT(*) AS n FROM passage_events GROUP BY access").fetchall()
        last = db.execute("SELECT e.*,p.full_name FROM passage_events e LEFT JOIN people p ON p.id=e.person_id ORDER BY e.id DESC LIMIT 1").fetchone()
    counts = {row["access"]: row["n"] for row in rows}
    return {"allowed": counts.get("allowed", 0), "denied": counts.get("denied", 0),
            "last": dict(last) if last else None}
