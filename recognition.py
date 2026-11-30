"""OpenCV YuNet face detection and SFace embedding comparison."""
import base64
import os

import cv2
import numpy as np
from fastapi import FastAPI, HTTPException, Request

from common import BASE
from storage import connect, ensure_schema, now

app = FastAPI(title="Face recognition node")
MODELS = BASE / "models"
DETECTOR_FILE = MODELS / "face_detection_yunet_2023mar.onnx"
RECOGNIZER_FILE = MODELS / "face_recognition_sface_2021dec.onnx"
THRESHOLD = float(os.getenv("SFACE_COSINE_THRESHOLD", "0.50"))
detector = None
recognizer = None


def decode_image(payload: bytes) -> np.ndarray:
    if not payload or len(payload) > 8_000_000:
        raise HTTPException(413, "Image must be smaller than 8 MB")
    image = cv2.imdecode(np.frombuffer(payload, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise HTTPException(400, "Invalid image")
    h, w = image.shape[:2]
    if h < 100 or w < 100 or h * w > 8_000_000:
        raise HTTPException(400, "Image dimensions must be at least 100 px and at most 8 MP")
    return image


def locate(image: np.ndarray):
    h, w = image.shape[:2]
    detector.setInputSize((w, h))
    _, faces = detector.detect(image)
    if faces is None or len(faces) == 0:
        return None, "no_face", 0
    if len(faces) != 1:
        return None, "multiple_faces", len(faces)
    return faces[0], "ok", 1


def feature_of(image: np.ndarray, face: np.ndarray) -> np.ndarray:
    return recognizer.feature(recognizer.alignCrop(image, face)).astype(np.float32).copy()


def face_bbox(face: np.ndarray, image: np.ndarray) -> list[float]:
    h, w = image.shape[:2]
    return [round(float(face[0] / w), 4), round(float(face[1] / h), 4),
            round(float(face[2] / w), 4), round(float(face[3] / h), 4)]


def seed_demo() -> None:
    demos = [("001", "Студент 1", "Студент", 1),
             ("002", "Студент 2", "Студент", 0),
             ("003", "Преподаватель 1", "Преподаватель", 1)]
    for person_id, name, role, allowed in demos:
        path = BASE / "samples" / "enrolled" / f"{person_id}.png"
        if not path.exists():
            continue
        with connect() as db:
            if db.execute("SELECT 1 FROM people WHERE id=?", (person_id,)).fetchone() or db.execute(
                    "SELECT 1 FROM demo_seed_suppressed WHERE person_id=?", (person_id,)).fetchone():
                continue
        image = decode_image(path.read_bytes())
        face, status, _ = locate(image)
        if status != "ok":
            raise RuntimeError(f"Demo image {path.name}: {status}")
        embedding = feature_of(image, face)
        ok, jpg = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 88])
        if not ok:
            raise RuntimeError(f"Cannot encode {path.name}")
        with connect() as db:
            if db.execute("SELECT 1 FROM demo_seed_suppressed WHERE person_id=?",
                          (person_id,)).fetchone():
                continue
            db.execute("INSERT OR IGNORE INTO people VALUES (?,?,?,?,?,?)",
                       (person_id, name, role, allowed, jpg.tobytes(), now()))
            db.execute("INSERT OR IGNORE INTO face_templates(person_id,embedding,model,created_at) VALUES (?,?,?,?)",
                       (person_id, embedding.tobytes(), "OpenCV SFace 2021dec", now()))


@app.on_event("startup")
def startup():
    global detector, recognizer
    ensure_schema()
    if not DETECTOR_FILE.exists() or not RECOGNIZER_FILE.exists():
        raise RuntimeError("OpenCV models are missing from models/")
    detector = cv2.FaceDetectorYN.create(str(DETECTOR_FILE), "", (320, 320), 0.70, 0.30, 5000)
    recognizer = cv2.FaceRecognizerSF.create(str(RECOGNIZER_FILE), "")
    seed_demo()


@app.get("/health")
def health():
    with connect() as db:
        count = db.execute("SELECT COUNT(*) FROM face_templates").fetchone()[0]
    return {"ok": detector is not None and recognizer is not None, "templates": count,
            "algorithm": "OpenCV YuNet + SFace"}


@app.post("/extract")
async def extract(request: Request):
    image = decode_image(await request.body())
    face, status, count = locate(image)
    if status != "ok":
        raise HTTPException(422, {"reason": status, "face_count": count})
    embedding = feature_of(image, face)
    ok, jpg = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 88])
    if not ok:
        raise HTTPException(400, "Image encoding failed")
    return {"embedding_b64": base64.b64encode(embedding.tobytes()).decode(),
            "photo_b64": base64.b64encode(jpg.tobytes()).decode(),
            "bbox": face_bbox(face, image)}


@app.post("/recognize")
async def recognize(request: Request):
    image = decode_image(await request.body())
    face, status, count = locate(image)
    common = {"threshold_percent": round(THRESHOLD * 100, 1), "face_count": count}
    if status != "ok":
        return {**common, "person_id": None, "recognition_result": status,
                "similarity_percent": 0.0, "bbox": None}
    embedding = feature_of(image, face)
    with connect() as db:
        rows = db.execute("SELECT person_id,embedding FROM face_templates").fetchall()
    best_id, best_score = None, -1.0
    for row in rows:
        template = np.frombuffer(row["embedding"], dtype=np.float32).copy().reshape(1, -1)
        score = float(recognizer.match(embedding, template, cv2.FaceRecognizerSF_FR_COSINE))
        if score > best_score:
            best_id, best_score = row["person_id"], score
    matched = best_id is not None and best_score >= THRESHOLD
    return {**common, "person_id": best_id if matched else None,
            "recognition_result": "success" if matched else "unknown",
            "similarity_percent": round(max(0.0, min(100.0, best_score * 100)), 1),
            "bbox": face_bbox(face, image)}
