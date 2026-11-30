"""Authorization and atomic person/template registration."""
import base64
import binascii
import re
import sqlite3

from fastapi import FastAPI, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from storage import connect, ensure_schema, now

app = FastAPI(title="Authorization and registry node")
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")


@app.on_event("startup")
def startup():
    ensure_schema()


class Recognition(BaseModel):
    person_id: str | None = None
    recognition_result: str
    similarity_percent: float = 0.0
    camera_id: str = "CAM_01"


class PersonCreate(BaseModel):
    id: str
    full_name: str = Field(min_length=1, max_length=100)
    role: str = Field(min_length=1, max_length=60)
    allowed: bool = True
    embedding_b64: str
    photo_b64: str


class AccessUpdate(BaseModel):
    allowed: bool


@app.get("/health")
def health():
    with connect() as db:
        count = db.execute("SELECT COUNT(*) FROM people").fetchone()[0]
    return {"ok": True, "people": count}


@app.get("/people")
def list_people():
    with connect() as db:
        rows = db.execute("SELECT p.id,p.full_name,p.role,p.allowed,p.created_at,COUNT(t.id) AS templates FROM people p LEFT JOIN face_templates t ON t.person_id=p.id GROUP BY p.id ORDER BY p.created_at DESC").fetchall()
    return [dict(row) for row in rows]


@app.get("/people/{person_id}/photo")
def photo(person_id: str):
    with connect() as db:
        row = db.execute("SELECT photo FROM people WHERE id=?", (person_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Person not found")
    return Response(content=row["photo"], media_type="image/jpeg")


@app.post("/people", status_code=201)
def create_person(person: PersonCreate):
    if not ID_RE.fullmatch(person.id):
        raise HTTPException(422, "ID may contain only letters, numbers, _ and -")
    try:
        embedding = base64.b64decode(person.embedding_b64, validate=True)
        photo_bytes = base64.b64decode(person.photo_b64, validate=True)
    except (ValueError, binascii.Error):
        raise HTTPException(422, "Invalid image or face template")
    if len(embedding) != 512 or not (1000 <= len(photo_bytes) <= 6_000_000):
        raise HTTPException(422, "Invalid image or face template size")
    try:
        with connect() as db:
            db.execute("INSERT INTO people(id,full_name,role,allowed,photo,created_at) VALUES (?,?,?,?,?,?)",
                       (person.id, person.full_name.strip(), person.role.strip(), int(person.allowed), photo_bytes, now()))
            db.execute("INSERT INTO face_templates(person_id,embedding,model,created_at) VALUES (?,?,?,?)",
                       (person.id, embedding, "OpenCV SFace 2021dec", now()))
    except sqlite3.IntegrityError:
        raise HTTPException(409, "This ID already exists")
    return {"id": person.id, "full_name": person.full_name.strip(), "role": person.role.strip(),
            "allowed": person.allowed, "templates": 1}


@app.patch("/people/{person_id}/access")
def update_access(person_id: str, update: AccessUpdate):
    with connect() as db:
        cur = db.execute("UPDATE people SET allowed=? WHERE id=?", (int(update.allowed), person_id))
    if cur.rowcount == 0:
        raise HTTPException(404, "Person not found")
    return {"id": person_id, "allowed": update.allowed}


@app.delete("/people/{person_id}")
def delete_person(person_id: str):
    with connect() as db:
        cur = db.execute("DELETE FROM people WHERE id=?", (person_id,))
        if cur.rowcount == 0:
            raise HTTPException(404, "Person not found")
        # Deleted demo people must not be recreated by recognition startup.
        db.execute("INSERT OR IGNORE INTO demo_seed_suppressed(person_id) VALUES (?)",
                   (person_id,))
    return {"id": person_id, "deleted": True}


@app.post("/authorize")
def authorize(result: Recognition):
    person = None
    if result.recognition_result == "success" and result.person_id:
        with connect() as db:
            person = db.execute("SELECT id,full_name,role,allowed FROM people WHERE id=?", (result.person_id,)).fetchone()
    allowed = bool(person and person["allowed"])
    if allowed:
        reason = "allowed"
    elif result.recognition_result != "success":
        reason = result.recognition_result
    elif person is None:
        reason = "unknown_id"
    else:
        reason = "no_permission"
    return {"person_id": result.person_id, "full_name": person["full_name"] if person else None,
            "role": person["role"] if person else None,
            "access": "allowed" if allowed else "denied", "reason": reason,
            "turnstile_id": "TUR_01"}
