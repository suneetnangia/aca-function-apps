from datetime import datetime, timezone
from unittest.mock import MagicMock, Mock

import grpc
import pytest
from durabletask.azuremanaged.client import DurableTaskSchedulerClient
from durabletask.client import OrchestrationState, OrchestrationStatus
from fastapi.testclient import TestClient
from pydantic import ValidationError

from fastapi_function_app import fastapi_app
from fastapi_function_app.fastapi_app import app


@pytest.fixture
def scheduler(monkeypatch):
    scheduler = MagicMock(spec=DurableTaskSchedulerClient)
    scheduler.__enter__.return_value = scheduler
    factory = Mock(return_value=scheduler)
    monkeypatch.setattr(fastapi_app, "DurableTaskSchedulerClient", factory)
    return scheduler, factory


@pytest.fixture
def client(scheduler):
    with TestClient(app) as test_client:
        yield test_client


@pytest.mark.parametrize(
    ("query", "message"),
    [("", "Hello, World!"), ("?name=Azure", "Hello, Azure!")],
)
def test_hello(client, query, message):
    response = client.get(f"/api/hello{query}")

    assert response.status_code == 200
    assert response.json() == {"message": message}


def test_hello_user(client):
    response = client.post("/api/helloUser", json={"name": "Azure"})

    assert response.status_code == 200
    assert response.json() == {"message": "Hello, Azure!"}


@pytest.mark.parametrize("body", [{}, {"name": 123}, {"name": ""}])
def test_hello_user_rejects_invalid_names(client, body):
    response = client.post("/api/helloUser", json=body)

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "name"]


def test_docs_and_openapi_use_the_same_prefix(client):
    docs = client.get("/api/docs")
    schema = client.get("/api/openapi.json")

    assert docs.status_code == 200
    assert "/api/openapi.json" in docs.text
    assert schema.status_code == 200
    assert set(schema.json()["paths"]) == {
        "/api/hello",
        "/api/helloUser",
        "/api/helloDurable",
        "/api/status/{instance_id}",
    }


def test_durable_routes_schedule_with_functions_taskhub(monkeypatch, scheduler):
    monkeypatch.delenv("DTS_TASKHUB", raising=False)
    monkeypatch.delenv("DTS_AUTHENTICATION", raising=False)
    mock_client, factory = scheduler
    mock_client.schedule_new_orchestration.return_value = "instance-123"
    mock_client.get_orchestration_state.return_value = None

    with TestClient(app) as client:
        response = client.post("/api/helloDurable", json={"name": "Azure"})
        missing = client.get("/api/status/missing")

    assert factory.call_args.kwargs["taskhub"] == "default"
    mock_client.schedule_new_orchestration.assert_called_once_with(
        "hello_orchestrator", input={"name": "Azure"}
    )
    assert response.status_code == 202
    assert response.json()["statusQueryGetUri"] == "http://testserver/api/status/instance-123"
    assert missing.status_code == 404


def test_durable_scheduler_errors_are_reported(client, scheduler, caplog):
    scheduler[0].schedule_new_orchestration.side_effect = grpc.RpcError("offline")

    response = client.post("/api/helloDurable", json={"name": "Azure"})

    assert response.status_code == 503
    assert "Durable Task Scheduler request failed" in caplog.text


def test_durable_status_returns_completed_result(client, scheduler):
    timestamp = datetime(2026, 1, 1, tzinfo=timezone.utc)
    scheduler[0].get_orchestration_state.return_value = OrchestrationState(
        instance_id="instance-123",
        name="hello_orchestrator",
        runtime_status=OrchestrationStatus.COMPLETED,
        created_at=timestamp,
        last_updated_at=timestamp,
        serialized_input='{"name":"Azure"}',
        serialized_output='{"message":"Hello, Azure!"}',
        serialized_custom_status=None,
        failure_details=None,
    )

    response = client.get("/api/status/instance-123")

    assert response.status_code == 200
    assert response.json()["runtimeStatus"] == "Completed"
    assert response.json()["output"] == {"message": "Hello, Azure!"}


@pytest.mark.parametrize("body", [{}, {"name": ""}, {"name": 123}])
def test_durable_starter_rejects_invalid_input(client, scheduler, body):
    assert client.post("/api/helloDurable", json=body).status_code == 422
    scheduler[0].schedule_new_orchestration.assert_not_called()


def test_invalid_authentication_fails_startup(monkeypatch, scheduler):
    monkeypatch.setenv("DTS_AUTHENTICATION", "invalid")
    with pytest.raises(ValidationError):
        with TestClient(app):
            pass
    scheduler[1].assert_not_called()


def test_azure_scheduler_uses_credentials_and_tls(monkeypatch, scheduler):
    monkeypatch.setenv("DTS_AUTHENTICATION", "azure")
    monkeypatch.setenv("DTS_TASKHUB", "production-hub")
    credential = MagicMock()
    credential.__enter__.return_value = credential
    monkeypatch.setattr(fastapi_app, "DefaultAzureCredential", Mock(return_value=credential))

    with TestClient(app):
        assert scheduler[1].call_args.kwargs["taskhub"] == "production-hub"
        assert scheduler[1].call_args.kwargs["token_credential"] is credential
        assert scheduler[1].call_args.kwargs["secure_channel"] is True

    credential.__exit__.assert_called_once()
