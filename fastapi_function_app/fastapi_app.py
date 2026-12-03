import logging
import os
from collections.abc import AsyncGenerator
from contextlib import ExitStack, asynccontextmanager
from typing import Annotated, Literal
from urllib.parse import quote

import grpc
from azure.identity import DefaultAzureCredential
from durabletask.azuremanaged.client import DurableTaskSchedulerClient
from durabletask.client import OrchestrationStatus
from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


class DtsSettings(BaseModel):
    host_address: str = Field(min_length=1)
    taskhub: str = Field(min_length=1)
    authentication: Literal["none", "azure"]


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[dict[str, DurableTaskSchedulerClient]]:
    settings = DtsSettings.model_validate({
        "host_address": os.environ.get("DTS_HOST_ADDRESS", "dts:8080"),
        "taskhub": os.environ.get("DTS_TASKHUB", "default"),
        "authentication": os.environ.get("DTS_AUTHENTICATION", "none"),
    })
    with ExitStack() as stack:
        credential = (
            stack.enter_context(DefaultAzureCredential())
            if settings.authentication == "azure"
            else None
        )
        client = stack.enter_context(
            DurableTaskSchedulerClient(
                host_address=settings.host_address,
                taskhub=settings.taskhub,
                token_credential=credential,
                secure_channel=credential is not None,
            )
        )
        yield {"scheduler": client}

app = FastAPI(
    title="Hello API",
    docs_url="/api/docs",
    redoc_url=None,
    openapi_url="/api/openapi.json",
    lifespan=lifespan,
)
router = APIRouter()


class HelloRequest(BaseModel):
    name: str = Field(min_length=1, strict=True)


STATUS_NAMES = {
    OrchestrationStatus.PENDING: "Pending",
    OrchestrationStatus.RUNNING: "Running",
    OrchestrationStatus.COMPLETED: "Completed",
    OrchestrationStatus.FAILED: "Failed",
    OrchestrationStatus.TERMINATED: "Terminated",
    OrchestrationStatus.CONTINUED_AS_NEW: "ContinuedAsNew",
    OrchestrationStatus.SUSPENDED: "Suspended",
}
TERMINAL_STATUSES = {
    OrchestrationStatus.COMPLETED,
    OrchestrationStatus.FAILED,
    OrchestrationStatus.TERMINATED,
}


def get_scheduler(request: Request) -> DurableTaskSchedulerClient:
    return request.state.scheduler


Scheduler = Annotated[DurableTaskSchedulerClient, Depends(get_scheduler)]


@app.exception_handler(grpc.RpcError)
async def scheduler_unavailable(_request: Request, exc: grpc.RpcError) -> JSONResponse:
    logger.error("Durable Task Scheduler request failed", exc_info=exc)
    return JSONResponse(
        {"detail": "Durable Task Scheduler unavailable"},
        status_code=503,
        headers={"Retry-After": "10"},
    )


@router.get("/health", include_in_schema=False)
def health(client: Scheduler) -> dict[str, str]:
    client.get_orchestration_state("__healthcheck__", fetch_payloads=False)
    return {"status": "ok"}


@router.get("/api/hello")
def hello(name: str = "World") -> dict[str, str]:
    return {"message": f"Hello, {name}!"}


@router.post("/api/helloUser")
def hello_user(request: HelloRequest) -> dict[str, str]:
    return {"message": f"Hello, {request.name}!"}


@router.post("/api/helloDurable", status_code=202)
def start_hello(request: Request, body: HelloRequest, client: Scheduler) -> JSONResponse:
    instance_id = client.schedule_new_orchestration(
        "hello_orchestrator", input=body.model_dump()
    )
    status_url = str(
        request.url_for(
            "get_orchestration_status", instance_id=quote(instance_id, safe="")
        )
    )
    return JSONResponse(
        {"id": instance_id, "statusQueryGetUri": status_url},
        status_code=202,
        headers={"Location": status_url, "Retry-After": "10"},
    )


@router.get("/api/status/{instance_id}")
def get_orchestration_status(
    instance_id: str, request: Request, client: Scheduler
) -> JSONResponse:
    state = client.get_orchestration_state(instance_id, fetch_payloads=True)
    if state is None:
        return JSONResponse(
            {"detail": "Orchestration instance not found"}, status_code=404
        )

    terminal = state.runtime_status in TERMINAL_STATUSES
    payload = {
        "name": state.name,
        "instanceId": state.instance_id,
        "runtimeStatus": STATUS_NAMES[state.runtime_status],
        "input": state.get_input(),
        "output": state.get_output(),
        "customStatus": state.get_custom_status(),
        "createdTime": state.created_at.isoformat(),
        "lastUpdatedTime": state.last_updated_at.isoformat(),
    }
    if state.failure_details is not None:
        payload["failureDetails"] = {
            "errorType": state.failure_details.error_type,
            "errorMessage": state.failure_details.message,
            "stackTrace": state.failure_details.stack_trace,
        }
    return JSONResponse(
        payload,
        status_code=200 if terminal else 202,
        headers={} if terminal else {"Location": str(request.url), "Retry-After": "10"},
    )


app.include_router(router)
