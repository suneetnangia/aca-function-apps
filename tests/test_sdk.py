import json
import signal
from datetime import datetime, timezone
from unittest.mock import MagicMock, Mock, sentinel

import grpc
import pytest
from durabletask.azuremanaged.client import DurableTaskSchedulerClient
from durabletask.azuremanaged.worker import DurableTaskSchedulerWorker
from durabletask.client import OrchestrationState, OrchestrationStatus
from durabletask.task import FailureDetails, OrchestrationContext
from fastapi.testclient import TestClient
from pydantic import ValidationError

import sdk_app
import sdk_worker
from sdk_settings import get_settings
from sdk_tasks import hello_orchestrator, say_hello


@pytest.fixture
def scheduler(monkeypatch):
    client = MagicMock(spec=DurableTaskSchedulerClient)
    client.__enter__.return_value = client
    monkeypatch.setattr(sdk_app, "DurableTaskSchedulerClient", Mock(return_value=client))
    return client


@pytest.fixture
def api(scheduler):
    with TestClient(sdk_app.app) as client:
        yield client
    scheduler.__exit__.assert_called_once()


def test_starter_schedules_validated_input_and_returns_short_url(api, scheduler):
    scheduler.schedule_new_orchestration.return_value = "instance:123+456"

    response = api.post("/api/helloDurable", json={"name": "Azure"})

    scheduler.schedule_new_orchestration.assert_called_once_with(
        "hello_orchestrator", input={"name": "Azure"}
    )
    status_url = "http://testserver/api/status/instance%3A123%2B456"
    assert response.status_code == 202
    assert response.json() == {
        "id": "instance:123+456",
        "statusQueryGetUri": status_url,
    }
    assert response.headers["Location"] == status_url
    assert response.headers["Retry-After"] == "10"


@pytest.mark.parametrize("body", ["{}", '{"name":123}', '{"name":""}', "{", ""])
def test_starter_rejects_invalid_input_without_scheduling(api, scheduler, body):
    response = api.post(
        "/api/helloDurable", content=body, headers={"Content-Type": "application/json"}
    )

    assert response.status_code == 422
    assert response.json()["detail"]
    scheduler.schedule_new_orchestration.assert_not_called()


@pytest.mark.parametrize(
    "runtime_status, output, expected_code",
    [
        (OrchestrationStatus.PENDING, None, 202),
        (OrchestrationStatus.RUNNING, None, 202),
        (OrchestrationStatus.SUSPENDED, None, 202),
        (OrchestrationStatus.CONTINUED_AS_NEW, None, 202),
        (OrchestrationStatus.COMPLETED, {"message": "Hello, Azure!"}, 200),
        (OrchestrationStatus.FAILED, None, 200),
        (OrchestrationStatus.TERMINATED, None, 200),
    ],
)
def test_status_maps_sdk_state_and_polling_headers(
    api, scheduler, runtime_status, output, expected_code
):
    timestamp = datetime(2026, 1, 1, tzinfo=timezone.utc)
    failure = (
        FailureDetails("Activity failed", "ValueError", "activity traceback")
        if runtime_status == OrchestrationStatus.FAILED
        else None
    )
    scheduler.get_orchestration_state.return_value = OrchestrationState(
        instance_id="instance-123",
        name="hello_orchestrator",
        runtime_status=runtime_status,
        created_at=timestamp,
        last_updated_at=timestamp,
        serialized_input='{"name":"Azure"}',
        serialized_output=json.dumps(output) if output is not None else None,
        serialized_custom_status='{"step":"greeting"}',
        failure_details=failure,
    )

    response = api.get("/api/status/instance-123")

    scheduler.get_orchestration_state.assert_called_once_with(
        "instance-123", fetch_payloads=True
    )
    assert response.status_code == expected_code
    payload = response.json()
    assert payload["instanceId"] == "instance-123"
    assert payload["runtimeStatus"] == runtime_status.name.title().replace("_", "")
    assert payload["input"] == {"name": "Azure"}
    assert payload["output"] == output
    assert payload["customStatus"] == {"step": "greeting"}
    assert payload["createdTime"] == timestamp.isoformat()
    assert payload["lastUpdatedTime"] == timestamp.isoformat()
    if failure:
        assert payload["failureDetails"] == {
            "errorType": "ValueError",
            "errorMessage": "Activity failed",
            "stackTrace": "activity traceback",
        }
    if expected_code == 202:
        assert response.headers["Location"] == response.request.url
        assert response.headers["Retry-After"] == "10"
    else:
        assert "Location" not in response.headers
        assert "Retry-After" not in response.headers


def test_missing_instance_returns_not_found(api, scheduler):
    scheduler.get_orchestration_state.return_value = None

    response = api.get("/api/status/missing")

    assert response.status_code == 404
    assert response.json() == {"detail": "Orchestration instance not found"}


@pytest.mark.parametrize("route", ["/api/helloDurable", "/api/status/instance-123", "/health"])
def test_scheduler_rpc_failure_is_logged_and_returns_unavailable(
    api, scheduler, caplog, route
):
    scheduler.schedule_new_orchestration.side_effect = grpc.RpcError("offline")
    scheduler.get_orchestration_state.side_effect = grpc.RpcError("offline")

    response = (
        api.post(route, json={"name": "Azure"})
        if route == "/api/helloDurable"
        else api.get(route)
    )

    assert response.status_code == 503
    assert response.json() == {"detail": "Durable Task Scheduler unavailable"}
    assert "Durable Task Scheduler request failed" in caplog.text


def test_health_checks_the_scheduler_not_just_the_web_server(api, scheduler):
    scheduler.get_orchestration_state.return_value = None

    assert api.get("/health").status_code == 200
    scheduler.get_orchestration_state.assert_called_once_with(
        "__healthcheck__", fetch_payloads=False
    )


def test_sdk_app_exposes_only_durable_routes(api):
    assert api.get("/api/hello").status_code == 404
    assert api.post("/api/helloUser", json={"name": "Azure"}).status_code == 404
    assert set(api.get("/api/openapi.json").json()["paths"]) == {
        "/api/helloDurable",
        "/api/status/{instance_id}",
    }


def test_sdk_orchestration_yields_activity_and_returns_its_result():
    context = Mock(spec=OrchestrationContext)
    context.call_activity.return_value = sentinel.activity_task
    orchestration = hello_orchestrator(context, {"name": "Azure"})

    assert next(orchestration) is sentinel.activity_task
    result = say_hello(Mock(), "Azure")
    with pytest.raises(StopIteration) as completed:
        orchestration.send(result)

    context.call_activity.assert_called_once_with(say_hello, input="Azure")
    assert completed.value.value == {"message": "Hello, Azure!"}


def test_worker_stays_running_until_shutdown_then_closes(monkeypatch):
    worker = MagicMock(spec=DurableTaskSchedulerWorker)
    worker.__enter__.return_value = worker
    monkeypatch.setattr(
        sdk_worker, "DurableTaskSchedulerWorker", Mock(return_value=worker)
    )
    shutdown = Mock()
    monkeypatch.setattr(sdk_worker.threading, "Event", Mock(return_value=shutdown))
    register_signal = Mock()
    monkeypatch.setattr(sdk_worker.signal, "signal", register_signal)

    def wait_for_shutdown():
        worker.start.assert_called_once()
        worker.__exit__.assert_not_called()
        handlers = {call.args[0]: call.args[1] for call in register_signal.call_args_list}
        handlers[signal.SIGTERM](signal.SIGTERM, None)
        shutdown.set.assert_called_once()

    shutdown.wait.side_effect = wait_for_shutdown

    sdk_worker.main()

    worker.add_orchestrator.assert_called_once_with(hello_orchestrator)
    worker.add_activity.assert_called_once_with(say_hello)
    worker.__exit__.assert_called_once()


@pytest.mark.parametrize("variable", ["DTS_HOST_ADDRESS", "DTS_TASKHUB"])
def test_empty_scheduler_configuration_fails_explicitly(monkeypatch, variable):
    monkeypatch.setenv(variable, "")

    with pytest.raises(ValidationError):
        get_settings()
