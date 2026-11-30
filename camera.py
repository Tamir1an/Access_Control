"""Browser gateway and capture/orchestration node."""
import time
from itertools import cycle

import httpx
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from common import BASE, RECOGNITION_URLS, AUTH_URL, TURNSTILE_URL, EVENTS_URL

app = FastAPI(title="Camera and web gateway")
app.mount("/static", StaticFiles(directory=BASE / "web"), name="static")
recognition_nodes = cycle(RECOGNITION_URLS)


@app.get("/")
def index():
    return FileResponse(BASE / "web" / "index.html")


@app.get("/health")
def health():
    return {"ok": True}


async def inspect(image: bytes, camera_id: str, client: httpx.AsyncClient):
    recognition = {"person_id": None, "recognition_result": "service_unavailable",
                   "similarity_percent": 0.0, "threshold_percent": 50.0, "bbox": None}
    decision = {"person_id": None, "full_name": None, "role": None,
                "access": "denied", "reason": "service_unavailable", "turnstile_id": "TUR_01"}
    try:
        r = await client.post(f"{next(recognition_nodes)}/recognize", content=image,
                              headers={"Content-Type": "image/jpeg"})
        r.raise_for_status()
        recognition = r.json()
        r = await client.post(f"{AUTH_URL}/authorize", json={**recognition, "camera_id": camera_id})
        r.raise_for_status()
        decision = r.json()
    except (httpx.HTTPError, ValueError):
        pass  # Any unavailable node means no opening command.
    return {**recognition, **decision, "camera_id": camera_id}


async def scan_image(image: bytes, camera_id: str, commit: bool):
    if not image or len(image) > 8_000_000:
        raise HTTPException(413, "Image must be smaller than 8 MB")
    start = time.perf_counter()
    async with httpx.AsyncClient(timeout=8.0) as client:
        result = await inspect(image, camera_id, client)
        if not commit:
            return result
        turnstile_state = "closed"
        try:
            r = await client.post(f"{TURNSTILE_URL}/decision", json={"person_id": result["person_id"],
                                   "access": result["access"]})
            r.raise_for_status()
            turnstile_state = r.json()["state"]
        except (httpx.HTTPError, ValueError, KeyError):
            result["access"] = "denied"
            result["reason"] = "turnstile_unavailable"
        elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
        event = {"camera_id": camera_id, "person_id": result["person_id"],
                 "similarity_percent": result["similarity_percent"],
                 "recognition_result": result["recognition_result"],
                 "access": result["access"], "reason": result["reason"],
                 "turnstile_state": turnstile_state if result["access"] == "allowed" else "closed",
                 "elapsed_ms": elapsed_ms}
        try:
            await client.post(f"{EVENTS_URL}/events", json=event)
        except httpx.HTTPError:
            result["journal_warning"] = "Event service unavailable"
        return {**result, **event}


@app.post("/api/scan")
async def live_scan(request: Request, camera_id: str = "CAM_01"):
    return await scan_image(await request.body(), camera_id, False)


@app.post("/api/passage")
async def live_passage(request: Request, camera_id: str = "CAM_01"):
    return await scan_image(await request.body(), camera_id, True)


@app.post("/passage")
async def passage(file: UploadFile = File(...), camera_id: str = "CAM_01"):
    return await scan_image(await file.read(), camera_id, True)


@app.post("/demo/{sample_name}")
async def demo(sample_name: str, camera_id: str = "CAM_01"):
    if sample_name not in {"001", "002", "003", "unknown"}:
        raise HTTPException(404, "Unknown demo sample")
    return await scan_image((BASE / "samples" / "test" / f"{sample_name}.png").read_bytes(), camera_id, True)


@app.post("/api/people", status_code=201)
async def enroll(id: str = Form(...), full_name: str = Form(...), role: str = Form(...),
                 allowed: bool = Form(True), file: UploadFile = File(...)):
    image = await file.read()
    if not image or len(image) > 8_000_000:
        raise HTTPException(413, "Image must be smaller than 8 MB")
    async with httpx.AsyncClient(timeout=12.0) as client:
        try:
            r = await client.post(f"{RECOGNITION_URLS[0]}/extract", content=image,
                                  headers={"Content-Type": file.content_type or "image/jpeg"})
            r.raise_for_status()
            extracted = r.json()
            r = await client.post(f"{AUTH_URL}/people", json={"id": id, "full_name": full_name,
                                  "role": role, "allowed": allowed, **extracted})
            r.raise_for_status()
            return r.json()
        except httpx.HTTPStatusError as exc:
            try:
                detail = exc.response.json().get("detail", exc.response.text)
            except ValueError:
                detail = exc.response.text
            raise HTTPException(exc.response.status_code, detail)
        except httpx.HTTPError:
            raise HTTPException(503, "Registration service unavailable")


async def proxy_json(url: str):
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            r = await client.get(url)
            r.raise_for_status()
            return r.json()
    except httpx.HTTPError:
        raise HTTPException(503, "Service unavailable")


@app.get("/api/people")
async def people():
    return await proxy_json(f"{AUTH_URL}/people")


@app.get("/api/people/{person_id}/photo")
async def person_photo(person_id: str):
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            r = await client.get(f"{AUTH_URL}/people/{person_id}/photo")
            r.raise_for_status()
            return Response(content=r.content, media_type="image/jpeg")
    except httpx.HTTPError:
        raise HTTPException(404, "Photo unavailable")


@app.patch("/api/people/{person_id}/access")
async def person_access(person_id: str, request: Request):
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            r = await client.patch(f"{AUTH_URL}/people/{person_id}/access", content=await request.body(),
                                   headers={"Content-Type": "application/json"})
            r.raise_for_status()
            return r.json()
    except httpx.HTTPStatusError as exc:
        raise HTTPException(exc.response.status_code, exc.response.text)
    except httpx.HTTPError:
        raise HTTPException(503, "Authorization service unavailable")


@app.delete("/api/people/{person_id}")
async def delete_person(person_id: str):
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            r = await client.delete(f"{AUTH_URL}/people/{person_id}")
            r.raise_for_status()
            return r.json()
    except httpx.HTTPStatusError as exc:
        raise HTTPException(exc.response.status_code, exc.response.json().get("detail"))
    except httpx.HTTPError:
        raise HTTPException(503, "Authorization service unavailable")


@app.get("/api/events")
async def events():
    return await proxy_json(f"{EVENTS_URL}/events")


@app.get("/api/stats")
async def stats():
    return await proxy_json(f"{EVENTS_URL}/stats")


@app.get("/api/turnstile")
async def turnstile():
    return await proxy_json(f"{TURNSTILE_URL}/state")


@app.get("/api/status")
async def status():
    nodes = {"camera": "http://127.0.0.1:8001", "recognition": RECOGNITION_URLS[0],
             "authorization": AUTH_URL, "turnstile": TURNSTILE_URL, "events": EVENTS_URL}
    out = {"camera": True}
    async with httpx.AsyncClient(timeout=2.0) as client:
        for name, url in nodes.items():
            if name == "camera":
                continue
            try:
                out[name] = (await client.get(f"{url}/health")).status_code == 200
            except httpx.HTTPError:
                out[name] = False
    if len(RECOGNITION_URLS) > 1:
        try:
            async with httpx.AsyncClient(timeout=2.0) as client:
                out["recognition2"] = (await client.get(f"{RECOGNITION_URLS[1]}/health")).status_code == 200
        except httpx.HTTPError:
            out["recognition2"] = False
    return out
