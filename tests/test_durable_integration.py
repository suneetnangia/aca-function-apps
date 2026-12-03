import os
import time
from urllib.parse import urlsplit

import httpx
import pytest


def test_asgi_host_exposes_fastapi_routes():
    base_url = os.environ.get("ASGI_TEST_BASE_URL")
    if not base_url:
        pytest.skip("Set ASGI_TEST_BASE_URL to a running FastAPI Functions host.")

    with httpx.Client(base_url=base_url, timeout=10) as client:
        assert client.get("/api/hello", params={"name": "Azure"}).json() == {
            "message": "Hello, Azure!"
        }
        assert client.post("/api/helloUser", json={"name": "Azure"}).json() == {
            "message": "Hello, Azure!"
        }
        assert client.get("/api/docs").status_code == 200
        paths = client.get("/api/openapi.json").json()["paths"]
        assert "/api/helloDurable" in paths
        assert "/api/status/{instance_id}" in paths


def test_durable_workflow_completes_against_local_dts():
    base_url = os.environ.get("DURABLE_TEST_BASE_URL")
    if not base_url:
        pytest.skip("Set DURABLE_TEST_BASE_URL to a running Functions or SDK API with DTS.")

    with httpx.Client(base_url=base_url, timeout=10) as client:
        started = client.post("/api/helloDurable", json={"name": "Azure"})
        assert started.status_code == 202, started.text
        payload = started.json()
        assert payload["id"]
        assert started.headers["Location"] == payload["statusQueryGetUri"]
        status_url = urlsplit(payload["statusQueryGetUri"])
        assert status_url.path == f"/api/status/{payload['id']}"
        assert not status_url.query

        deadline = time.monotonic() + 60
        while True:
            response = client.get(payload["statusQueryGetUri"])
            response.raise_for_status()
            status = response.json()
            if status["runtimeStatus"] == "Completed":
                assert status["output"] == {"message": "Hello, Azure!"}
                break
            assert status["runtimeStatus"] not in {
                "Failed", "Terminated", "Canceled"
            }, status
            assert time.monotonic() < deadline, status
            time.sleep(0.5)

        missing = client.get(f"/api/status/missing-{payload['id']}")
        assert missing.status_code == 404
        assert missing.json()["detail"] == "Orchestration instance not found"

        invalid = client.post("/api/helloDurable", json={})
        assert invalid.status_code == 422
        assert invalid.json()["detail"]
