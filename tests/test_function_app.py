import asyncio
import json
from inspect import signature, unwrap
from unittest.mock import AsyncMock, Mock, sentinel

import azure.durable_functions as df
import azure.functions as func
import pytest

from worker_function_app.function_app import app


@pytest.fixture(scope="module")
def functions():
    return {
        function.get_function_name(): function
        for function in app.get_functions()
    }


def test_function_app_keeps_triggers_but_not_durable_http_routes(functions):
    bindings = {
        name: json.loads(function.get_function_json())["bindings"]
        for name, function in functions.items()
    }
    routes = {
        binding["route"]
        for function_bindings in bindings.values()
        for binding in function_bindings
        if binding["type"] == "httpTrigger"
    }
    assert routes == {"health"}
    assert any(binding["type"] == "orchestrationTrigger" for binding in bindings["hello_orchestrator"])
    assert any(binding["type"] == "activityTrigger" for binding in bindings["say_hello"])


@pytest.fixture(scope="module")
def health_handler(functions):
    return unwrap(functions["health"].get_user_function())


def test_health_handler_parameters_match_input_bindings(functions):
    function = functions["health"]
    bindings = json.loads(function.get_function_json())["bindings"]
    input_names = {binding["name"] for binding in bindings if binding["direction"] == "IN"}
    assert set(signature(function.get_user_function()).parameters) == input_names


def test_health_route_checks_dts(health_handler):
    request = func.HttpRequest(method="GET", url="http://localhost/health", body=b"")
    client = Mock(spec=df.DurableOrchestrationClient)
    client.get_status = AsyncMock(return_value=None)

    response = asyncio.run(health_handler(request, client))

    client.get_status.assert_awaited_once_with("__healthcheck__")
    assert response.status_code == 200
    assert json.loads(response.get_body()) == {"status": "ok"}


def test_hello_orchestrator_schedules_activity_and_returns_result(functions):
    handler = functions["hello_orchestrator"].get_user_function()
    context = Mock(spec=df.DurableOrchestrationContext)
    context.get_input.return_value = {"name": "Azure"}
    context.call_activity.return_value = sentinel.activity_task

    generator = handler.orchestrator_function(context)

    assert next(generator) is sentinel.activity_task
    with pytest.raises(StopIteration) as completed:
        generator.send(sentinel.activity_result)
    context.call_activity.assert_called_once_with("say_hello", "Azure")
    assert completed.value.value is sentinel.activity_result


def test_durable_orchestrator_schedules_and_replays_activity(functions):
    handler = functions["hello_orchestrator"].get_user_function()
    timestamp = "2026-01-01T00:00:00Z"
    history = [
        {"EventType": 12, "EventId": -1, "IsPlayed": False, "Timestamp": timestamp},
        {
            "EventType": 0, "EventId": -1, "IsPlayed": False,
            "Timestamp": timestamp, "Version": None,
        },
    ]
    context = {
        "history": history,
        "instanceId": "instance-123",
        "isReplaying": False,
        "parentInstanceId": None,
        "input": json.dumps({"name": "Azure"}),
    }

    pending = json.loads(handler(json.dumps(context)))
    assert pending["isDone"] is False
    assert pending["actions"][0][0]["functionName"] == "say_hello"
    assert json.loads(pending["actions"][0][0]["input"]) == "Azure"

    result = functions["say_hello"].get_user_function()("Azure")
    history.extend([
        {
            "EventType": 4, "EventId": 0, "IsPlayed": True,
            "Timestamp": timestamp, "Name": "say_hello", "Input": json.dumps("Azure"),
        },
        {
            "EventType": 5, "EventId": 1, "IsPlayed": False,
            "Timestamp": timestamp, "TaskScheduledId": 0, "Result": json.dumps(result),
        },
    ])
    context["isReplaying"] = True
    completed = json.loads(handler(json.dumps(context)))
    assert completed["isDone"] is True
    assert completed["output"] == {"message": "Hello, Azure!"}
