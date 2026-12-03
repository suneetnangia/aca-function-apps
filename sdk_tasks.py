from collections.abc import Generator

from durabletask.task import ActivityContext, OrchestrationContext, Task


def hello_orchestrator(
    context: OrchestrationContext, request: dict[str, str]
) -> Generator[Task[dict[str, str]], dict[str, str], dict[str, str]]:
    result = yield context.call_activity(say_hello, input=request["name"])
    return result


def say_hello(_context: ActivityContext, name: str) -> dict[str, str]:
    return {"message": f"Hello, {name}!"}
