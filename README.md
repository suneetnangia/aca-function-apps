# FastAPI with Durable Functions or the Durable Task SDK

A minimal version of the API in the
[Azure Functions + FastAPI tutorial](https://devblogs.microsoft.com/cosmosdb/building-your-first-serverless-http-api-on-azure-with-azure-functions-fastapi/).
Run FastAPI in an ASGI Function App with the Durable Functions worker, or use the independent standalone
SDK implementation in local containers representing an Azure Container Apps
(ACA) API/worker architecture.
Both implementations
expose a Durable hello workflow backed by Durable Task Scheduler (DTS).
The SDK container stack needs only Docker and the DTS emulator: no Azure
subscription, Azure login, Functions host, or Azurite is required.

## Prerequisites

- Docker with Docker Compose v2 running on your machine.
- For the SDK inner loop or Functions development: VS Code with the **Dev Containers** extension
  (`ms-vscode-remote.remote-containers`). The standalone SDK stack needs only Docker.

## Recommended: SDK inner loop in the dev container

Use this mode for normal code editing. Docker runs only the dependencies;
the API and worker run as reloadable Python processes inside the dev container.
No Docker CLI or Docker socket is needed inside the container.
The SDK API exposes the durable starter and status routes, not the synchronous
`/api/hello` and `/api/helloUser` routes.

1. Run **Dev Containers: Reopen in Container**. If the dev container already
   exists, run **Dev Containers: Rebuild and Reopen in Container** once to apply
   the updated emulator configuration and install the locked development
   dependencies. Recreating the DTS emulator can discard local orchestration
   history.
2. Run **Tasks: Run Task > Run SDK locally**. This compound task starts two
   processes in split task terminals:
   - The FastAPI SDK API on port **7073**, with Uvicorn automatic reload.
   - The SDK worker under `watchfiles`, which restarts it when
     [sdk_worker.py](sdk_worker.py), [sdk_tasks.py](sdk_tasks.py),
        or [sdk_settings.py](sdk_settings.py) changes.
     The watcher allows up to 60 seconds for graceful worker shutdown.
3. Open [Swagger UI](http://localhost:7073/api/docs). The existing
   [DTS dashboard](http://localhost:8082) shows the `sdk` task hub.
4. Run **Tasks: Run Task > Test SDK workflow locally** for an HTTP round trip
   through the API, DTS emulator, and worker.

Save Python changes and test again; no image rebuild is needed. The source is
already bind-mounted into the development container. Polling-based file watching
also works on Docker Desktop bind mounts. After changing Python dependencies,
run `uv sync --locked` and restart the two tasks. Rebuild the dev container only
when its image or service configuration changes.

Use **Tasks: Terminate Task** to stop each SDK task, or press `Ctrl+C` in each
task terminal. The compound task is started explicitly, not on every container
startup; DTS and Azurite start automatically with the dev container. Azurite is
used only by the optional Functions workflow.

The Functions worker uses port **7071**, its FastAPI ASGI host uses **7074**,
and both use task hub `default`; SDK
tasks use task hub `sdk` in the same emulator. Both can run at the same time.
The host Compose smoke-test stack below keeps port **7072** and its own DTS
emulator, so it does not conflict with this inner loop.

Worker restarts preserve history in DTS, but changing an orchestrator's durable
call sequence can break replay of existing instances. Keep in-flight
orchestrations replay-compatible; use new instances for local workflow changes.
Activities with side effects must remain idempotent.

### Debug the SDK API and worker

After the one-time dev-container rebuild above, stop both **Run SDK locally**
tasks before debugging. A second API would conflict on port 7073, and a second
worker could consume an orchestration instead of the worker being debugged.

Open **Run and Debug**, select a target from
[launch.json](.vscode/launch.json), and press **F5**:

| Target | Starts |
| --- | --- |
| **SDK: API** | FastAPI on port 7073 under the debugger |
| **SDK: Worker** | The SDK worker under the debugger |
| **SDK: API + worker** | Both debug targets; stopping either stops both |

Set breakpoints in [sdk_app.py](sdk_app.py) for the starter/status routes,
[sdk_tasks.py](sdk_tasks.py) for the orchestrator/activity.
Open [Swagger UI](http://localhost:7073/api/docs) and start an orchestration,
or run **Test SDK workflow locally**. The test has HTTP/polling timeouts, so
use Swagger when you need to stay paused at a breakpoint.

Debug targets intentionally run without reload/watchers for stable breakpoint
sessions. Use **Restart** after code edits; use **Run SDK locally** when you
prefer automatic reload without debugging. Neither debug target requires Docker
inside the dev container. Orchestrator breakpoints can be hit again during replay.

### Debug the Functions API and worker

Stop **Run Functions locally** and **Run FastAPI locally** before debugging to
free ports 7071 and 7074. Open **Run and Debug**, select **Functions: FastAPI +
worker**, and press **F5**. This starts two Functions hosts and attaches Python
debuggers on ports 9092 (FastAPI) and 9091 (durable worker). The individual **Functions:
FastAPI** and **Functions: Worker** targets are also available.

Set breakpoints in [function_app.py](worker_function_app/function_app.py) for the orchestrator and
activity, and in [fastapi_app.py](fastapi_function_app/fastapi_app.py) for the starter and status
routes. Open [Swagger UI](http://localhost:7074/api/docs) to start a workflow.
The host uses the `default` task hub and the local DTS/Azurite settings from
[worker settings](worker_function_app/local.settings.json). The ASGI host uses its own
[local settings](fastapi_function_app/local.settings.json). Restart the hosts
after editing code. Stopping the debugger may leave pre-launch tasks running;
use **Tasks: Terminate Task** if needed.

## Run with Azure Functions

1. Open this folder in VS Code.
2. Run **Dev Containers: Reopen in Container** from the Command Palette. If you
   already have the older HTTP-only dev container open, use **Dev Containers:
   Rebuild and Reopen in Container**.
3. Wait for the image build and dependency installation to finish. The container
   includes Python 3.12, uv, and Azure Functions Core Tools v4. Setup runs
   `uv sync --locked` to create `.venv` with the locked runtime and development
   dependencies, and initializes local settings for both Function Apps without
   overwriting existing settings. If present, the old root `local.settings.json`
   is copied to the worker folder. Docker Compose also starts the DTS
   emulator and Azurite on the same private network.
   If you already have worker settings, merge missing connection settings from
   [the worker example](worker_function_app/local.settings.json.example) into `Values`.
4. Run **Tasks: Run Task > Run Functions locally**, or use a container terminal:

   ```bash
   cd worker_function_app
   uv run --locked func start --port 7071 --address 0.0.0.0
   ```

5. The Functions app runs the orchestration and activity triggers and exposes a
   DTS-backed `/health` check. Start FastAPI separately as described below to
   access the workflow routes and Swagger UI.

The server runs in the foreground; press `Ctrl+C` to stop it. Port 7071 is
forwarded to your machine by VS Code.

The host binds to all interfaces inside the container so forwarded requests can
reach it. Keep forwarded ports private. DTS stores orchestration state; Azurite
provides the storage required by the Functions host. The extension bundle in
[host.json](worker_function_app/host.json) includes the AzureManaged DTS provider and is downloaded
on the first Functions startup, which requires internet access.

## Run the Durable workflow

With the Functions host and FastAPI running, start an orchestration:

```bash
curl -i -X POST 'http://localhost:7074/api/helloDurable' \
  -H 'Content-Type: application/json' \
  -d '{"name":"Azure"}'
```

The response is **202 Accepted**, with an instance `id`, a `Location` header, and
`statusQueryGetUri`. Both `Location` and
`statusQueryGetUri` point to the short `/api/status/{instance_id}` route, with no
webhook path or query string:

```bash
curl -i 'http://localhost:7074/api/status/<instance_id>'
```

Polling returns **202** with `Location` and `Retry-After` headers while the
orchestration is active, **200** for a terminal state, or **404** when the instance
does not exist. The response includes `instanceId`, `runtimeStatus`, timestamps,
input, and output when available. When `runtimeStatus` is `Completed`, `output` is:

```json
{"message":"Hello, Azure!"}
```

The starter validates a non-empty string `name` and returns **422** for invalid
input. It schedules `hello_orchestrator`, which yields
the `say_hello` activity; Durable Functions replays the orchestrator against
persisted history rather than rerunning completed activities.

Open the [DTS dashboard](http://localhost:8082) to inspect the `default` task hub,
instances, and history. VS Code forwards the dashboard from the `dts` service;
neither emulator publishes ports on the Docker host. Leave forwarded ports private.
The unauthenticated emulator connection (`Authentication=None`) is for local
development only. Azurite data is stored in a Compose volume; do not rely on DTS
emulator state surviving container recreation.

[The Compose configuration](.devcontainer/compose.yaml) starts and stops the
emulators with the dev container. It uses service DNS names `dts` and `azurite`,
not `localhost`, in [the worker settings example](worker_function_app/local.settings.json.example).
If running the Functions host outside this Compose network, you must publish
emulator ports and change those hostnames to reachable addresses.

The worker is a native `FunctionApp` with a DTS-backed `/health` check.
It does not expose the durable starter/status routes. The separate ASGI Function
App serves those routes and the synchronous API from `fastapi_app.py`, using
the Functions worker by default. The separate SDK entrypoint,
`sdk_app:app`, exposes its own Durable routes without Functions.

The status endpoint is anonymous, like the starter, for this local sample; it
does not require a Durable system key. Protect both routes before exposing them
publicly. The FastAPI starter does not expose Functions webhook management URLs.

For production, run the Functions host, configure real host storage and an Azure
DTS endpoint/task hub, and use managed identity with the **Durable Task Data
Contributor** role instead of `Authentication=None`. See Microsoft's
[DTS quickstart](https://learn.microsoft.com/azure/durable-task/durable-functions/quickstart-python-vscode).

## Run FastAPI with the Functions worker

Run **Run Functions locally** first, then run **Tasks: Run Task > Run FastAPI
locally** in another terminal, or:

```bash
cd fastapi_function_app
uv run --locked func start --port 7074 --address 0.0.0.0
```

Open [Swagger UI](http://localhost:7074/api/docs). FastAPI schedules
`hello_orchestrator` through DTS; the Functions host executes the existing
orchestration and activity triggers. Run **Test FastAPI Functions workflow
locally** to test the round trip. Stop either process with `Ctrl+C`.

The ASGI Function App reads [its local settings](fastapi_function_app/local.settings.json).
FastAPI defaults to `DTS_HOST_ADDRESS=dts:8080`,
`DTS_TASKHUB=default`, and `DTS_AUTHENTICATION=none` for the local emulator.
The host address is a gRPC host and port, without a URL scheme. If overriding
the endpoint or task hub, configure FastAPI and Functions to use the same
scheduler and task hub. Do not start the standalone SDK worker on the Functions
task hub: the workers have different registrations and can compete for work.

For Azure, set `DTS_HOST_ADDRESS` to the scheduler host and port (for example
`<scheduler-host>:443`), `DTS_TASKHUB` to the Functions hub, and
`DTS_AUTHENTICATION=azure`. This enables TLS and `DefaultAzureCredential`;
configure managed identity and assign appropriate DTS task-hub access. The
Functions host requires its own scheduler connection and identity. The local
`none` mode is unauthenticated and must not be used for production. Protect
the anonymous API routes before exposing them. Configure and verify Durable
scale rules for the Functions host separately; see
[DTS autoscaling](https://learn.microsoft.com/en-us/azure/durable-task/sdks/durable-task-scheduler-auto-scaling).

## Container smoke test: run the ACA-style SDK stack locally

Use this mode for image-level checks or CI, not every code edit.
Run these commands from this project directory in a **Docker-enabled host
terminal**, not inside the dev container (which has no Docker CLI or socket):

```bash
docker compose up --build --detach --wait api worker
```

[compose.yaml](compose.yaml) starts three services on a private Compose network:

| Service | Purpose | Host access |
| --- | --- | --- |
| `api` | FastAPI plus the DTS SDK client | [Swagger UI](http://localhost:7072/api/docs) |
| `worker` | Registered SDK orchestrator and activity | No published ports |
| `dts` | Local DTS emulator, with task hub `sdk` | [Dashboard](http://localhost:8083) |

The host ports bind to loopback only. These ports differ from the Functions
dev-container ports, and this Compose project has its own DTS emulator, so the
two implementations do not compete for work. The DTS gRPC port is not published.
Docker must be running Linux containers. Images target `linux/amd64`; ARM hosts
need Docker's x86-64 emulation enabled.

Start an orchestration:

```bash
curl -i -X POST 'http://localhost:7072/api/helloDurable' \
  -H 'Content-Type: application/json' \
  -d '{"name":"Azure"}'
```

Poll the `Location` URL returned by the starter:

```bash
curl -i 'http://localhost:7072/api/status/<instance_id>'
```

The HTTP contract matches the FastAPI/Functions workflow: **422** for invalid input,
**202** while active, **200** for a terminal state, and **404** when missing.
Completion returns `output: {"message":"Hello, Azure!"}`. The SDK starter returns
only `id` and `statusQueryGetUri`; Functions webhook management URLs are not
advertised because those handlers do not exist in the SDK app. Failed instances
include `failureDetails`. Scheduler RPC failures are logged and return **503**.
The `/health` endpoint makes a real DTS read, so container readiness checks
require both the API and its configured scheduler/task hub to be reachable.

### Test the complete container stack

Run the integration test in a fourth, short-lived container; no host Python
installation is needed:

```bash
docker compose --profile test run --build --rm tests
```

The command waits for the API's DTS-aware health check, then exercises
HTTP starter -> DTS -> worker -> activity -> status polling. It also checks
invalid input and missing instances.
The command exits nonzero if the test fails.

To check that work survives a worker restart:

```bash
docker compose stop worker
curl -i -X POST 'http://localhost:7072/api/helloDurable' \
  -H 'Content-Type: application/json' \
  -d '{"name":"Restart test"}'
# Poll the returned Location: the instance should remain active (HTTP 202).
docker compose start worker
# Poll the same Location until Completed (HTTP 200).
```

Leave the DTS container running during this test. Worker shutdown handles
SIGTERM gracefully; activity execution is at least once, so real activities
with side effects must be idempotent.

Inspect logs or clean up just this stack:

```bash
docker compose logs --tail 100 api worker dts
docker compose down
```

The emulator is disposable: do not rely on state surviving emulator recreation.
The root [Dockerfile](Dockerfile) builds one non-root runtime image for both API
and worker. The `test` target adds development dependencies and the integration
test; the default production target does not. [.dockerignore](.dockerignore)
excludes local settings and secrets.

This tests local containers and durable execution, **not the ACA control plane**:
ACA ingress, managed identity, autoscaling, and scale-to-zero need separate Azure
validation. No Azure deployment is performed or required. The SDK settings
deliberately use local unauthenticated, non-TLS gRPC; do not expose this setup
publicly or deploy it unchanged to Azure.

## Troubleshooting Azure Functions startup

If Core Tools reports `Can't determine project language` or
`Worker runtime cannot be 'None'`, the local settings may be missing when setup
has not run in an existing container. Create them without overwriting an
existing file:

```bash
if [ ! -f worker_function_app/local.settings.json ]; then
  cp worker_function_app/local.settings.json.example worker_function_app/local.settings.json
fi
if [ ! -f fastapi_function_app/local.settings.json ]; then
  cp fastapi_function_app/local.settings.json.example fastapi_function_app/local.settings.json
fi
```

Both examples set `Values.FUNCTIONS_WORKER_RUNTIME` to `python` and configure
host storage. The worker example also configures
`DURABLE_TASK_SCHEDULER_CONNECTION_STRING`; the ASGI example sets DTS client
environment variables. If a file already exists, merge missing settings from
its example, then restart the corresponding host. Connection errors to `dts` or `azurite` usually
mean the dev container needs to be rebuilt with Compose or an emulator has not
started. From a Docker-enabled host terminal, inspect the services with:

```bash
docker compose -f .devcontainer/compose.yaml ps
docker compose -f .devcontainer/compose.yaml logs dts azurite
```

## Try the API

```bash
curl 'http://localhost:7074/api/hello'
# {"message":"Hello, World!"}

curl 'http://localhost:7074/api/hello?name=Azure'
# {"message":"Hello, Azure!"}

curl -X POST 'http://localhost:7074/api/helloUser' \
  -H 'Content-Type: application/json' \
  -d '{"name":"Azure"}'
# {"message":"Hello, Azure!"}

curl -i -X POST 'http://localhost:7074/api/helloUser' \
  -H 'Content-Type: application/json' \
  -d '{}'
# HTTP 422 with validation details: name is required.
```

`name` in the POST body must be a non-empty string. The endpoints are anonymous
for this local sample; do not expose them publicly without reviewing access controls.

## Test

Inside the dev container, run **Tasks: Run Task > Test API**, or:

```bash
uv run --locked python -m pytest -q
```

[The API tests](tests/test_api.py) exercise FastAPI directly.
[The Function App tests](tests/test_function_app.py) verify the trigger
registrations, health check, activity output, and orchestration replay.
[The SDK tests](tests/test_sdk.py) cover SDK scheduling, validation, status
translation, failure reporting, health checks, and worker shutdown. They also
verify that the SDK app exposes only its durable routes.
These unit tests require no running server or Azure resources. The integration
test is skipped unless explicitly enabled.

To run only the Function App tests:

```bash
uv run --locked python -m pytest tests/test_function_app.py -q
```

For a real round trip through FastAPI, the Functions host, DTS, and Azurite,
run **Run Functions locally** and **Run FastAPI locally**, then execute
**Test FastAPI Functions workflow locally**, or:

```bash
DURABLE_TEST_BASE_URL=http://localhost:7074 ASGI_TEST_BASE_URL=http://localhost:7074 \
  uv run --locked python -m pytest tests/test_durable_integration.py -q
```

[The integration test](tests/test_durable_integration.py) works with either the
FastAPI/Functions or SDK API. It requires a 202 response
with a short status URL, polls for completion for up to 60 seconds, and checks
the greeting output.

## Python dependencies

[pyproject.toml](pyproject.toml) declares runtime dependencies and the `dev`
dependency group. [uv.lock](uv.lock) locks their resolved versions.

```bash
uv add <package>
uv add --dev <package>
uv sync --locked
```

Keep both files together when changing dependencies. No manual virtual
environment activation is needed with `uv run`.

## How it fits together

- [fastapi_app.py](fastapi_function_app/fastapi_app.py) defines the HTTP APIs;
  [function_app.py](fastapi_function_app/function_app.py) hosts them via ASGI.
- [function_app.py](worker_function_app/function_app.py) registers the durable
  orchestrator and activity in a separate Functions worker.
- [host.json](fastapi_function_app/host.json) disables the API host route prefix.
  The worker's [host.json](worker_function_app/host.json) configures the AzureManaged DTS
  backend.
- [.devcontainer/](.devcontainer/) defines the development environment, DTS
  emulator with separate `default`/`sdk` task hubs, and Azurite.
- [.vscode/tasks.json](.vscode/tasks.json) provides the SDK compound task,
  API reload, worker watching, and separate Functions/SDK integration tests.
- [sdk_app.py](sdk_app.py) exposes only the SDK starter/status routes and owns
  the client lifecycle, independently of the Functions app.
- [sdk_tasks.py](sdk_tasks.py) defines the SDK orchestrator/activity;
  [sdk_worker.py](sdk_worker.py) registers them and runs until SIGINT or SIGTERM.
- [sdk_settings.py](sdk_settings.py) validates local DTS connection settings.
- [Dockerfile](Dockerfile) packages FastAPI and the SDK worker without the
  Functions host; [compose.yaml](compose.yaml) wires both to a local DTS emulator.

Unlike the tutorial's set-based responses, this sample returns JSON objects
with a `message` field.
