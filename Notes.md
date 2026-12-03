1. Local testing for Azurite and DTS works fine using docker compose in a dev container.

2. Native Python Functions do not automatically generate Swagger; Microsoft's [.NET-only extension](https://github.com/Azure/azure-functions-openapi-extension/issues/571) is now in [maintenance mode](https://github.com/Azure/azure-functions-openapi-extension).
   Consider the community [azure-functions-openapi](https://github.com/yeongseon/azure-functions-openapi-python) package (verify durable decorator compatibility), Azure API Management, or FastAPI with the Durable Task SDK.

3. An ACA SDK worker can scale to zero using the [`azure-durabletask-scheduler` scaler](https://learn.microsoft.com/en-us/azure/durable-task/sdks/durable-task-scheduler-auto-scaling); configure orchestration and activity rules and allow for cold-start latency.

