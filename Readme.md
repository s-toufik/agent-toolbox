# agent-toolbox

An MCP server that gives the homelab's agents their hands: tools to read data, work with files and run Python, and a sandbox where those tools are plain functions. It also republishes the tools of other MCP servers (Grafana, PostgreSQL) as its own. It serves its tools by scope, one endpoint each, so every agent discovers only the tools meant for it.

- [Using agent-toolbox](#using-agent-toolbox): run it, connect a client, know each tool and scope, configure it.
- [Working on agent-toolbox](#working-on-agent-toolbox): how it is built, where things live, how to add a tool, test and release it.

## Using agent-toolbox

### What it does

```text
  agent (agent-runtime) ── Bearer token with tool:use ──► agent-toolbox  /mcp · /mcp/<scope>
                                                          │
                     file_reader, file_writer ───────────►│ working directory (a volume)
                     python_executor ─► sandbox ──────────│ calls its scope's tools as functions
                     grafana_* ──────────────────────────►│ grafana-mcp ──► Grafana (Viewer token)
                     postgres_*, kitchen_* ──────────────►│ postgres-mcp ──► PostgreSQL (read-only role mcp)
```

### Run it

Requirements: Python 3.14 and [uv](https://docs.astral.sh/uv/).

1. Install:

   ```bash
   make install_dev
   ```

2. Configure: copy `.env.example` to `.env` and set `WORKING_DIRECTORY`, the Keycloak values and the URLs of the MCP servers to republish (empty skips one).
3. Start it on port 8001:

   ```bash
   make run
   ```

| What | Where |
|---|---|
| MCP, streamable HTTP | `http://<host>:8001/mcp` (every tool) and `http://<host>:8001/mcp/<scope>` |
| Health | `GET /actuator/health`, with `/health/liveness` and `/health/readiness`; it lists each external server `UP` or `DOWN` with since when and why |
| Version | `GET /actuator/info` |

In the homelab it runs at `http://agent-toolbox.apps.svc/mcp/<scope>` inside the cluster, and under `https://homelab.<tailnet>/api/toolbox` behind the portal.

### Connect a client

Every MCP endpoint needs a Keycloak access token for the audience `homelab-api` with the realm role in `APP_REQUIRED_ROLE`, `tool:use` in the homelab. A call without one gets `401`. `/actuator/*` stays open for the probes.

The homelab's agents get their token from their own Keycloak service account (client credentials), whose role `tool:use` comes from the apps registry (`client.roles`). Their connector:

```yaml
toolbox:
  name: toolbox
  type: mcp
  base_url: ${oc.env:TOOLBOX_URL}
  timeout: 30
  transport: streamable_http
```

To try the tools by hand, the MCP Inspector works against the same URL with a token in its `Authorization` header:

```bash
npx @modelcontextprotocol/inspector
```

Only requests whose `Host` is in `TOOLBOX_ALLOWED_HOSTS` are accepted, which protects against DNS rebinding. The homelab allows `homelab.<tailnet>` and `agent-toolbox.apps.svc:*`.

### The tools

An MCP client lists the tools (`tools/list`) with their descriptions and full input and output schemas: the server is the reference. The agents read the list at start-up and then every minute.

| Tool | Does | Inputs |
|---|---|---|
| `file_reader` | returns a file: a document for `json`, `yml`, `yaml`; rows for `csv`, `xlsx`, `xls` (first sheet) and `parquet`, with dates as ISO strings and binary cells in base64; text for `md`, `txt`, `svg`, where `start` and `count` pick a range of lines | `file_path`, `start`, `count` |
| `file_writer` | writes (replaces) a file in the same formats: a list of row objects for `csv`, `xlsx` and `parquet`; `xls` is read-only | `file_path`, `data` |
| `python_executor` | runs Python and returns the variable `result` and what the code printed; on failure, what it printed and the traceback of its own lines | `code` |

**The working directory.** With `WORKING_DIRECTORY` set, every file a tool reads or writes lives there, and a relative path names the same file in a tool call and in `python_executor` code. Access outside it is refused. In the homelab it is a 5 Gi volume.

**The Python sandbox** runs each piece of code in its own process:

- the modules of pycraftcore's allowlist: pandas, numpy, matplotlib, datetime and the others listed in the tool's description;
- 256 MB of memory, at most 8 runs at a time, and a hard timeout;
- with `SANDBOX_TOOL_ACCESS=true`, the scope's other tools are functions in the code that return exactly what the tool returns; a failing call raises `ToolError`. Their results stay in the sandbox: only `result` and what the code prints come back.

The tool's description keeps the same size however many tools there are: a lead sentence, a few rules (call tools with keyword arguments, use it for heavy work and return a summary or a file path, look at a tool's data shape first, pass plain JSON values) and the names of the tools the code can call.

```python
import pandas as pd

rows = postgres_execute_sql(
    sql="SELECT course, COUNT(*) AS recipes FROM kitchen.recipes GROUP BY course"
)
df = pd.DataFrame(rows["result"])
file_writer(file_path="recipes_by_course.csv", data=df.to_dict("records"))
result = df.sort_values("recipes", ascending=False).head(3).to_dict("records")
```

### Tools from other MCP servers

The toolbox republishes the tools of other MCP servers as its own: listed in `tools/list`, called the same way, and functions in `python_executor` code. Each server's tools carry its prefix, and their names are made valid Python (`list-schemas` → `postgres_list_schemas`). A parameter whose name is not a Python name, such as Grafana's `for`, `from` or `filter-query`, keeps its name for the client.

| Server | Prefix | URL variable | Transport | In the homelab |
|---|---|---|---|---|
| [Grafana MCP](https://github.com/grafana/mcp-grafana) | `grafana_` | `GRAFANA_MCP_URL` | streamable HTTP | `grafana-mcp` 2.8.0; its Grafana token has the Viewer role, so writes are refused by Grafana |
| [postgres-mcp](https://github.com/crystaldba/postgres-mcp) | `postgres_` | `POSTGRES_MCP_URL` | SSE | `postgres-mcp` 0.3.0, `--access-mode=restricted`: read-only SQL with a 30 s timeout, as the role `mcp` on the database `kitchen_atelier` |

- A server whose URL is empty is skipped. The others are read at start-up and again in the background, so the order the pods start in does not matter:
  - each server has its own loop, so one that is down never slows the others;
  - a server that does not answer is retried after 5 s, then 10, 20, 40, and every 60 s; its tools appear as soon as it answers, with no restart;
  - a server that answers is read again every 60 s, so the tools it adds, changes or drops follow, in `python_executor`'s functions too;
  - `MCP_REFRESH_INTERVAL`, `MCP_RETRY_DELAY` and `MCP_MAX_RETRY_DELAY` change these numbers for every server; the `refresh` block of each connector in `config/<APP_ENV>/connector/mcp.yml` holds them. Leave a variable unset rather than empty;
  - a server that stops answering keeps its tools listed: a call returns "its server may be down or restarting; try again later" until it is back;
  - a scope that cannot take a server's tools logs `External MCP '<name>': its tools could not all be served: <reason>`, and the other scopes still get them.
- The readiness probe is about the toolbox itself, so one server down never takes the toolbox's own tools away.
- What a server may do is decided where it runs; the toolbox republishes what it offers. To keep only some of a server's tools, list their remote names under its operation's `tools` in `config/<APP_ENV>/operation/mcp.yml`.

The PostgreSQL tools:

| Tool | Parameters |
|---|---|
| `postgres_list_schemas` | none |
| `postgres_list_objects` | `schema_name` (required), `object_type` (`table` by default, or `view`, `sequence`, `extension`) |
| `postgres_get_object_details` | `schema_name` and `object_name` (required), `object_type` (as above) |
| `postgres_execute_sql` | `sql`: a read-only query |
| `postgres_explain_query` | `sql` (required), `analyze` (default false; when true the query runs), `hypothetical_indexes` (`{table, columns, using}`; not with `analyze`) |
| `postgres_get_top_queries` | `sort_by` (`resources` by default, or `total_time`, `mean_time`), `limit` (default 10) |
| `postgres_analyze_workload_indexes` | `max_index_size_mb` (default 10000), `method` (`dta` by default, or `llm`) |
| `postgres_analyze_query_indexes` | `queries` (up to 10, required), `max_index_size_mb`, `method` |
| `postgres_analyze_db_health` | `health_type` (`all` by default, or a comma-separated list of `index`, `connection`, `vacuum`, `sequence`, `replication`, `buffer`, `constraint`) |

Grafana's tools change with its version. The toolbox logs each scope's tools when it starts, and `tools/list` on a scope's endpoint gives their parameters:

```bash
make logs APP=agent-toolbox | grep 'Tools of scope'
```

```bash
kubectl --context homelab -n apps logs deploy/agent-toolbox | grep 'Tools of scope'
```

### Scopes

| Scope | Endpoint | Tools |
|---|---|---|
| `all` | `/mcp` | every tool |
| `observation` | `/mcp/observation` | `grafana_*` |
| `security` | `/mcp/security` | `grafana_*` |
| `analysis` | `/mcp/analysis` | `postgres_*`, `file_reader`, `file_writer`, `python_executor` |
| `coding` | `/mcp/coding` | `file_reader`, `file_writer`, `python_executor` |
| `kitchen` | `/mcp/kitchen` | `python_executor`, `kitchen_query`, `recipes_table`, `recipe_versions_table`, `ingredients_table` |
| `travel` | `/mcp/travel` | `python_executor` |

- **An endpoint shows and calls only its scope's tools,** so an agent cannot reach a tool outside its scope through it.
- **`python_executor` only where a scope lists it.** Each scope has its own: its description lists, and its code can call, only that scope's tools.
- **Tools from other servers** join or leave each scope whose patterns match them while the toolbox runs.
- **A scope can publish a tool under its own name, with fixed arguments:** an entry with `name`, `tool` (the tool it builds on), an optional `description` and `arguments`. The fixed arguments leave the schema, are sent on every call and cannot be set by the caller. The kitchen scope does this:

  ```yaml
  tools:
    - python_executor
    - name: recipes_table
      tool: postgres_get_object_details
      description: Show the columns, constraints and indexes of the kitchen recipes table.
      arguments: { schema_name: kitchen, object_name: recipes, object_type: table }
  ```

  - The name must be a Python identifier that is not a builtin, `ToolError`, `WORKING_DIRECTORY` or `result`, so code can call it.
  - A wrapped tool named like its tool locks that tool in the scope; it never falls back to the unlocked one. A pattern may not match a wrapped tool's name.
  - At start-up, a wrapped tool whose arguments do not fit its tool, or whose tool does not exist while its server answers, stops the toolbox with the reason. One whose server is down is a warning, and it appears once the server answers.
  - Fixed arguments narrow what a tool reaches; they do not make raw SQL safe. A tool that takes a whole query (`kitchen_query` on `postgres_execute_sql`) reaches whatever its server's role can read, which is why the role `mcp` reads only `kitchen_atelier`.

The kitchen scope's tools:

| Tool | Built on | Does |
|---|---|---|
| `kitchen_query` | `postgres_execute_sql` | a read-only query on the kitchen tables; its description explains `recipes`, `recipe_versions` and `ingredients` |
| `recipes_table` | `postgres_get_object_details` | the columns, constraints and indexes of `kitchen.recipes` |
| `recipe_versions_table` | `postgres_get_object_details` | the same for `kitchen.recipe_versions` |
| `ingredients_table` | `postgres_get_object_details` | the same for `kitchen.ingredients` (CIQUAL nutrition per 100 g) |

### Configure

| Variable | Means |
|---|---|
| `APP_ENV` | the folder of `config/` to read: `debug` locally, `deploy` in the homelab, where the image copies `config/debug` to `config/deploy` |
| `LOG_LEVEL` | `DEBUG`, `INFO`, `WARNING`, `ERROR` or `CRITICAL`; `INFO` when unset |
| `CONFIGURATION_DIR` | where `config/` is (`./config` by default) |
| `DEPLOYMENT_ENVIRONMENT` | the label `/actuator/info` shows |
| `APP_ROOT_PATH` | the path prefix in front of the app, `/api/toolbox` in the homelab |
| `OIDC_ISSUER`, `OIDC_JWKS_URL`, `OIDC_AUDIENCE`, `APP_REQUIRED_ROLE` | who signs the tokens, the audience they must carry (default `homelab-api`) and the realm role a caller needs |
| `TOOLBOX_URL` | the URL clients use; it sets the MCP path. The listening address comes from Granian (`--host`, `--port`, or `GRANIAN_HOST`, `GRANIAN_PORT` in the image) |
| `TOOLBOX_ALLOWED_HOSTS` | the `Host` values requests may carry, comma-separated; `host:*` allows any port |
| `WORKING_DIRECTORY` | the folder the file tools and the sandbox are confined to |
| `SANDBOX_TOOL_ACCESS` | `true` makes the scope's tools callable from `python_executor` code |
| `GRAFANA_MCP_URL`, `POSTGRES_MCP_URL` | the MCP servers to republish; empty skips one |
| `MCP_REFRESH_INTERVAL`, `MCP_RETRY_DELAY`, `MCP_MAX_RETRY_DELAY` | how often the servers are read again, and the first and longest wait after a failure |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | an OTLP receiver; empty sends nothing |

`config/root.yml` sets the log level and lists what exists; `config/<APP_ENV>/connector/` defines the MCP connectors and telemetry, `operation/` the external servers' operations and the scopes, `server/asgi.yml` the server and its token check.

### Logs and traces

Every line has one format; the third column is the request id the client sent in `X-Request-ID`. Tool calls made from sandboxed code keep the id of the request that started them.

```text
2026-09-27 10:47:47.785 | INFO     | my-conversation | invoke_tool_usecase:invoke:23 - tool 'file_reader' invoked
```

With `OTEL_EXPORTER_OTLP_ENDPOINT` set, the lines also go to the receiver and every MCP request is a span (`tools/list`, `tools/call <tool>`). A caller that sends its trace context in the request's `_meta`, as the MCP SDK does, gets the toolbox's span in its own trace: an agent's tool calls appear under its `run_tools` step. Notifications get no span. In the homelab: `make logs APP=agent-toolbox`, and the traces in Grafana, Explore, Tempo.

## Working on agent-toolbox

### How it is built

Hexagonal: the domain, the use cases and the tools know nothing about MCP or the web framework. They speak to MCP through pycraftcore's framework-free ports (`pycraftcore.mcp`: `ToolServer` to publish tools, `McpClient` to call other servers). The MCP SDK and Starlette are met only at the edge, in `src/bootstrap/application/mcp_sdk/`, through pycraftcore's `mcp_sdk` and `web_starlette` toolkits.

```text
  bootstrap/application/mcp_sdk/        bootstrap/container/              agent_toolbox/
  ───────────────────────────────       ────────────────────              ──────────────
  create_mcp_sdk_app                    ToolboxContainer                  ToolBinder ──► InvokeToolUseCase ──► Tool.run
    one MCP server per scope ─────────►   serve({scope: ToolServer})        ServedTool     validates, logs,      │
    SdkToolServer (pycraftcore)           boot: bind scopes, start          per Tool       maps failures         ├─► a file tool
    actuator, Keycloak token check        the reconciler                                                         │
                                          actuator (pycraftcore.web)      SandboxToolBridge ──► InvokeToolUseCase └─► ExecutePython ──► PythonSandbox
                                                                          McpToolProvider ──► McpClient (SdkMcpClient)
                                          ReconcileExternalTools ──► ToolCatalog ──► McpToolPublisher (per scope)
```

The import-linter contracts in `.importlinter` enforce it, run by `make imports`, `make check`, pre-commit and CI: no agent, LangChain or LangGraph imports; no framework in the domain; `agent_toolbox/` never imports `mcp`, `starlette` or pycraftcore's `mcp_sdk` and `web_starlette`; in `bootstrap/`, only `bootstrap/application/mcp_sdk/` imports them, and `bootstrap/di/` may build pycraftcore's `SdkMcpClient`.

Direct calls and calls from sandboxed code go through the same `InvokeToolUseCase`, so they return the same thing; `tests/contract/test_tool_parity.py` checks it.

### Layout

| Path | Holds |
|---|---|
| `src/agent_toolbox/domain/` | `ToolScope`, `WorkingDirectory`, `SandboxRun`, `DependencyHealth`, `ToolFailure`, `UnknownToolException` |
| `src/agent_toolbox/application/catalog/` | `ToolCatalog` (the live list of tools), `ScopedToolCatalog` and `AliasedTool` (a scope's view, with its wrapped tools) |
| `src/agent_toolbox/application/use_case/` | `InvokeToolUseCase`, `ReconcileExternalTools` |
| `src/agent_toolbox/application/port/` | `Tool` (the base of every tool), `ToolLookup`, `ToolProvider`, `ToolPublisher`, `CodeSandboxPort` |
| `src/agent_toolbox/adapter/inbound/mcp/` | `ToolBinder` (a tool → a pycraftcore `ServedTool`), `McpToolPublisher` (adds and removes tools while it runs) |
| `src/agent_toolbox/adapter/inbound/sandbox/` | `SandboxToolBridge`: sandboxed code calls the tools |
| `src/agent_toolbox/adapter/outbound/` | the tools by area (`file/`, `code/`), `mcp/` (other servers' tools, prefixed), `sandbox/` (`PythonSandbox`) |
| `src/bootstrap/configuration/` | `ProcessSettings`, `ServerParameters` and the configuration loader |
| `src/bootstrap/di/` | `ToolboxDI`, composing `InternalToolsDI`, `SandboxDI`, `ExternalMcpDI` and `ScopesDI` |
| `src/bootstrap/container/` | `ToolboxContainer`: serves each scope, boots and stops the reconciler, builds the actuator |
| `src/bootstrap/application/` | `toolbox_application.py` (the Granian factory) and `mcp_sdk/`, the only code that knows the MCP SDK and Starlette |
| `devops/docker/Dockerfile`, `devops/helm/values.yml` | the image, and the app's values for the app chart: env, the working-directory volume, resources |
| `tests/` | unit, contract and architecture tests; `tests/bootstrap/` runs the app end to end |

### Add a tool

1. Define its input and output as pydantic models in `adapter/outbound/<area>/model/`. Field descriptions become the schema the agent reads.
2. Subclass `Tool[Input, Output]` with a `name`, a `description` written for the model and `async run(arguments)`. Raise `ToolFailure` with a clear message when a call cannot be served.
3. If it needs a backend, add a connector in `config/<APP_ENV>/connector/`, list it in `config/root.yml`, put its variables in `.env.example` and `devops/helm/values.yml`, and build the client in `InternalToolsDI`.
4. Return it from `InternalToolsDI.tools` and add its name to the scopes that offer it in `config/debug/operation/scope.yml`. It is then published at `/mcp` and those scopes' endpoints, and callable from `python_executor` code. The agents find it at their next refresh.
5. Add unit tests that mirror its module, and its row to [The tools](#the-tools).

```python
class CountRows(Tool[CountRowsInput, CountRowsOutput]):
    name = "count_rows"
    description = "Count the rows of a table."
    input_model = CountRowsInput
    output_model = CountRowsOutput

    async def run(self, arguments: CountRowsInput) -> CountRowsOutput: ...
```

### Add a scope or another server

- **A scope:** one `mcp` operation on the `self` connector in `config/debug/operation/scope.yml`, with its `name` and its patterns and wrapped tools as `tools`, listed under `operation:` in `config/root.yml`. An agent uses it by naming it as `tool_scope` in agent-runtime's `agents/<name>/agent.yml`: the agent adds `/<scope>` to its `TOOLBOX_URL` (`http://agent-toolbox.apps.svc/mcp` in the homelab).
- **A server:** a connector `external_mcp_<name>` in `config/<APP_ENV>/connector/mcp.yml` (its URL from an environment variable, `''` by default), an operation of the same name with its `prefix` in `config/<APP_ENV>/operation/mcp.yml`, both listed in `config/root.yml`, and the variable in `.env.example` and `devops/helm/values.yml`.

### Test

```bash
make check
```

```bash
make lint && make imports && make typecheck && make test
```

Pre-commit hooks:

```bash
uv run pre-commit install --hook-type pre-commit --hook-type pre-push
```

### Release

1. Bump `version` in `pyproject.toml`, then `uv lock`.
2. Merge develop into main, then tag main:

   ```bash
   git fetch origin && git tag vX.Y.Z origin/main && git push origin vX.Y.Z
   ```

3. CI builds, scans and signs the image and the chart on GHCR, then starts homelab-infra's promote workflow, which deploys the version.

A `vX.Y.Z-snapshot.N` tag on develop publishes a snapshot without deploying it. pycraftcore comes from PyPI: a change there is released first, then `uv lock --upgrade-package pycraftcore` here.

The image runs [Granian](https://github.com/emmett-framework/granian), configured with `GRANIAN_*` variables in the Dockerfile. Another Granian option is one more variable in the deployment, such as `GRANIAN_WORKERS_MAX_RSS=1024` to restart a worker that grows above 1 GiB, useful since `python_executor` runs model-written code.
