"""End-to-end checks against a running local stack."""
import asyncio
import os
import time
import uuid
from pathlib import Path

import httpx

BASE = os.getenv("CAMERA_URL", "http://127.0.0.1:8001")
SAMPLES = Path(__file__).resolve().parent / "samples" / "test"


async def main():
    async with httpx.AsyncClient(timeout=20) as client:
        for sample, access, state in [("001", "allowed", "open"), ("002", "denied", "closed"),
                                      ("003", "allowed", "open"), ("unknown", "denied", "closed")]:
            with (SAMPLES / f"{sample}.png").open("rb") as image:
                preview = (await client.post(f"{BASE}/api/scan", content=image.read())).json()
            assert preview["access"] == access and "similarity_percent" in preview, preview
            response = await client.post(f"{BASE}/demo/{sample}")
            response.raise_for_status()
            result = response.json()
            assert (result["access"], result["turnstile_state"]) == (access, state), result
            print(f'{sample}: {result["similarity_percent"]:.1f}%, {access}, {state}')

        person_id = "TEST_" + uuid.uuid4().hex[:8]
        with (SAMPLES / "unknown.png").open("rb") as image:
            response = await client.post(
                f"{BASE}/api/people",
                data={"id": person_id, "full_name": "Тестовый человек",
                      "role": "Студент", "allowed": "true"},
                files={"file": ("portrait.png", image, "image/png")},
            )
        response.raise_for_status()
        assert response.json()["id"] == person_id
        with (SAMPLES / "unknown.png").open("rb") as image:
            result = (await client.post(f"{BASE}/api/scan", content=image.read())).json()
        assert result["person_id"] == person_id and result["access"] == "allowed", result
        photo = await client.get(f"{BASE}/api/people/{person_id}/photo")
        assert photo.status_code == 200 and photo.headers["content-type"].startswith("image/jpeg")
        updated = await client.patch(f"{BASE}/api/people/{person_id}/access", json={"allowed": False})
        assert updated.status_code == 200
        with (SAMPLES / "unknown.png").open("rb") as image:
            result = (await client.post(f"{BASE}/api/scan", content=image.read())).json()
        assert result["person_id"] == person_id and result["access"] == "denied", result
        print("Enrollment, photo retrieval and access toggle: passed")

        removed = await client.delete(f"{BASE}/api/people/{person_id}")
        assert removed.status_code == 200 and removed.json()["deleted"] is True
        assert (await client.get(f"{BASE}/api/people/{person_id}/photo")).status_code == 404
        assert all(p["id"] != person_id for p in (await client.get(f"{BASE}/api/people")).json())
        with (SAMPLES / "unknown.png").open("rb") as image:
            result = (await client.post(f"{BASE}/api/scan", content=image.read())).json()
        assert result["recognition_result"] == "unknown" and result["person_id"] is None, result
        assert (await client.delete(f"{BASE}/api/people/{person_id}")).status_code == 404
        print("Deletion, photo/template removal and 404: passed")

        result = (await client.post(f"{BASE}/demo/001")).json()
        assert result["turnstile_state"] == "open"
        time.sleep(3.2)
        assert (await client.get(f"{BASE}/api/turnstile")).json()["open"] is False
        print("Automatic close: passed")
        assert len((await client.get(f"{BASE}/api/events")).json()) >= 5
        assert all((await client.get(f"{BASE}/api/status")).json().values())
        print("Event log and six nodes: passed")


if __name__ == "__main__":
    asyncio.run(main())
