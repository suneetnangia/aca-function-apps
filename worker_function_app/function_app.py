import json

import azure.durable_functions as df
import azure.functions as func


app = func.FunctionApp(http_auth_level=func.AuthLevel.ANONYMOUS)


durable = df.Blueprint()


@durable.route(
    route="health",
    methods=["GET"],
    auth_level=func.AuthLevel.ANONYMOUS,
)
@durable.durable_client_input(client_name="client")
async def health(
    req: func.HttpRequest, client: df.DurableOrchestrationClient
) -> func.HttpResponse:
    await client.get_status("__healthcheck__")
    return func.HttpResponse(
        json.dumps({"status": "ok"}),
        status_code=200,
        mimetype="application/json",
    )


@durable.orchestration_trigger(context_name="context")
def hello_orchestrator(context: df.DurableOrchestrationContext):
    # Orchestration logic for the hello_orchestrator
    result = yield context.call_activity("say_hello", context.get_input()["name"])    
    return result


@durable.activity_trigger(input_name="name")
def say_hello(name: str) -> dict[str, str]:
    return {"message": f"Hello, {name}!"}


app.register_functions(durable)
