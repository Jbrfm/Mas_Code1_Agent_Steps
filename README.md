# Python Agent with Groq and MCP

This project uses LangChain to connect a Groq model to four tools on a local Model Context Protocol (MCP) server.

`Agent -> MultiServerMCPClient -> stdio -> FastMCP -> tools`

## Set up on Windows

Install Python 3.12 and run the following commands from the project root in PowerShell:

```powershell
uv sync --locked --python 3.12
```

If you use `pip`, create a virtual environment and install the project in editable mode:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
```

`uv sync --locked` uses the versions in `uv.lock`. The `pip` command installs from the dependency ranges in `pyproject.toml`. To configure your IDE, run `Python: Select Interpreter` and select `.venv\Scripts\python.exe`.

## Run the London workshop exercise

The exercise analyzes morning and afternoon registration tables with `analyze_csv`, passes their row counts to `add`, analyzes attendee feedback with `analyze_text`, and uses `get_weather` to recommend a venue.

### Run locally without an API key

```powershell
.\.venv\Scripts\python.exe -m basic_agent.main --offline
```

This mode calls all four tools through the MCP server and prints the report in English. The sample data yields five registrations, one missing afternoon score, and an indoor venue recommendation based on the sample weather.

### Run with the Groq-backed agent

Create `.env` from the example if it does not already exist:

```powershell
Copy-Item .env.example .env
```

Set `OPENAI_API_KEY` in `.env` to your Groq API key. The project uses this variable name because the Groq endpoint is compatible with the OpenAI API. The default model is `openai/gpt-oss-20b`. Check your model access and quota in the Groq console. Git ignores `.env`. [Groq API keys](https://console.groq.com/keys)

```powershell
.\.venv\Scripts\python.exe -m basic_agent.main
```

You can also run the installed entry point:

```powershell
.\.venv\Scripts\basic-agent.exe
```

The agent starts the MCP server using the same Python interpreter, prints the discovered tools, and asks the model to write the report. The output includes tool calls and their results. The model's wording and tool call order may vary. If the API key is missing, the program prints setup instructions before sending a request.

### Try the agent's memory

Short-term memory keeps the report and its tool results available to follow-up questions. LangGraph's `InMemorySaver` restores the history from the same `thread_id` while the program is running. Each `--follow-up` adds a turn.

```powershell
.\.venv\Scripts\python.exe -m basic_agent.main --follow-up "From the workshop report, how many registrations were there and which group had a missing score?"
```

Long-term memory uses a separate MCP server. `remember` saves a fact in `memory.sqlite3` in the current directory and `recall` retrieves saved facts. Run these commands separately from the same directory to see the fact survive a restart.

```powershell
.\.venv\Scripts\python.exe -m basic_agent.main --prompt "Remember for future conversations that my workshop project is called Cedar."
.\.venv\Scripts\python.exe -m basic_agent.main --prompt "What is my saved workshop project name?"
```

The memory examples use the Groq-backed agent. `--offline` runs the four workshop tools directly.

## Available tools

- `add(a, b)` returns the sum of two integers.
- `get_weather(city)` returns sample weather for London or Paris.
- `analyze_text(text, top_k=5)` counts characters, words, unique words, and sentences, and returns the most frequent words. It supports English and Persian, normalizes Persian and Arabic variants of yeh and kaf, preserves Persian half-spaces, and includes common words in the counts. Sentence counts use ending punctuation.
- `analyze_csv(csv_text)` takes CSV text with a header and returns row and column counts, missing values by column, and the minimum, maximum, mean, and median of numeric columns. It reports invalid input as an error. Pass the CSV contents as text.

Both analysis tools accept up to 100,000 characters and use Python's standard library. For example, a `name,score` CSV with `Ali,18`, `Sara,20`, and `Reza,16` has a mean score of 18.

## MCP server and tests

The tool implementations are in `src/basic_agent/tools.py`. The FastMCP server registers them in `src/basic_agent/mcp_server.py`, and `src/basic_agent/main.py` connects the agent to that server with `langchain-mcp-adapters`. The workshop prompt and sample data are in `src/basic_agent/workshop.py`.

The unit and integration tests run without an API key and cover tool discovery and calls through MCP:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

The tests also check the offline workshop report, conversation history, persistence across MCP
server restarts, and whether the evaluation rejects wrong arguments, out-of-order calls, and
incorrect results.

To start the MCP server by itself:

```powershell
.\.venv\Scripts\python.exe -m basic_agent.mcp_server
```

The server waits for protocol messages on standard input. Press `Ctrl+C` to stop it. The server runs independently of Groq and `.env`.

## Evaluate the Groq-backed agent

Set the Groq key as described above, then repeat each evaluation case three times:

```powershell
.\.venv\Scripts\python.exe -m basic_agent.evaluate --runs 3
```

Use `--case workshop`, `--case weather`, or `--case memory` to run a single case. The workshop case
checks the four tools, the report, and a follow-up that uses conversation history. The weather
case checks routing and the Paris argument. The memory case saves a fact and recalls it from
a fresh agent. Each trial uses a temporary memory database.

The evaluator checks tool precision and recall, arguments, the order of dependent calls, and
the final answer. It asks for JSON so it can check facts without a second model. It reports the
tool sequence, tool-call count, model tokens when available, elapsed time, pass rate, and failures
by cause. Any failed trial makes the command exit with status 1.

## Dependencies

- `langchain` builds the agent.
- `langchain-openai` connects to Groq's OpenAI-compatible API.
- `langgraph` runs the agent workflow.
- `langchain-mcp-adapters` connects LangChain to the MCP tools.
- `mcp` provides the FastMCP server through the v1 SDK.
- `python-dotenv` loads configuration from `.env`.

## Submit the exercise

Include the source code, dependency files, `.env.example`, and a screenshot of a successful run. Leave `.env`, `.venv`, and `.tools` out of the submission.

## References

- [Groq quickstart](https://console.groq.com/docs/quickstart)
- [Groq OpenAI compatibility](https://console.groq.com/docs/openai)
- [Groq rate limits](https://console.groq.com/docs/rate-limits)
- [MCP Python SDK v1](https://py.sdk.modelcontextprotocol.io/v1/)
- [LangChain MCP Adapters](https://github.com/langchain-ai/langchain-mcp-adapters)

[basic_tool_call.md](basic_tool_call.md) describes the original WSL setup. This README covers the current Windows setup.
