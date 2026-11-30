"""Virtual turnstile. The caller must explicitly provide an allowed decision."""
from datetime import datetime, timezone
import time
from fastapi import FastAPI
from pydantic import BaseModel

app = FastAPI(title="Turnstile node")
state = {"open": False, "updated_at": None, "last_person_id": None}
open_until = 0.0


class Decision(BaseModel):
    person_id: str | None = None
    access: str = "denied"


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/state")
def get_state():
    if state["open"] and time.monotonic() >= open_until:
        state["open"] = False
    return state


@app.post("/decision")
def decide(decision: Decision):
    global open_until
    state.update(open=decision.access == "allowed" and bool(decision.person_id), updated_at=datetime.now(timezone.utc).isoformat(), last_person_id=decision.person_id)
    open_until = time.monotonic() + 3.0 if state["open"] else 0.0
    return {"turnstile_id": "TUR_01", "state": "open" if state["open"] else "closed"}
