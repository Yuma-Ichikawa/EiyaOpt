# Using EiyaOpt from an AI assistant

This page is about calling EiyaOpt from another app. To drop files into EiyaOpt itself, see [From documents to a proven plan](autopilot.md).

Language models are good at turning a situation into a model and poor at finding the best combination by themselves. EiyaOpt does the second part. It speaks the [Model Context Protocol](https://modelcontextprotocol.io) (MCP), so you can ask in plain words:

> A chair earns 45 and a desk 70. I have 100 wood and 90 hours. A chair takes 2 wood and 3 hours, a desk 5 and 2. How many of each should I make? Use EiyaOpt.

Solving happens on your computer and EiyaOpt sends nothing anywhere. What you type to the assistant is subject to that assistant's terms.

## Connect

**Settings → Use EiyaOpt from your AI** in the Studio shows a ready-made setting for each client. To write it by hand:

| Client | Setup |
| --- | --- |
| Claude (desktop) | Open the `.mcpb` file from the [releases](https://github.com/Yuma-Ichikawa/EiyaOpt/releases), or add the JSON below to `claude_desktop_config.json` |
| Claude Code | `claude mcp add --scope user eiyaopt -- eiyaopt mcp`. For the plugin with a modeling skill: `/plugin marketplace add Yuma-Ichikawa/EiyaOpt` |
| Cursor, Gemini CLI | Add the JSON below to `~/.cursor/mcp.json` or `~/.gemini/settings.json` |
| VS Code | `code --add-mcp '{"name":"eiyaopt","command":"eiyaopt","args":["mcp"]}'` |
| Codex | In `~/.codex/config.toml`: `[mcp_servers.eiyaopt]`, `command = "eiyaopt"`, `args = ["mcp"]` |
| ChatGPT | Register the `/mcp` address of a [server published over HTTPS](operations.md) as a connector |

```json
{ "mcpServers": { "eiyaopt": { "command": "eiyaopt", "args": ["mcp"] } } }
```

If you use the desktop app without Python, replace `eiyaopt` with `/Applications/EiyaOpt.app/Contents/MacOS/eiyaopt-cli` on a Mac, or `%LOCALAPPDATA%\Programs\EiyaOpt\eiyaopt-cli.exe` on Windows. While the Studio is open, `http://127.0.0.1:8000/mcp` works as well (Streamable HTTP).

## Tools

| Name | What it does |
| --- | --- |
| `solve_optimization` | Solves a model. Returns the plan, in words as well if it consists of routes, tasks or boxes, the limits without room and an explanation, and reports progress on the way |
| `check_model` | Reads a model without solving it. Returns its size, a tidy version and a link that opens it in the Studio |
| `suggest_relaxation` | If no plan exists, finds which limits to relax, and by how much |
| `compare_scenarios` | Solves several variants of one model |
| `suggest_alternatives` | Finds plans of nearly the same value that look different |
| `balance_goals` | Shows what one goal costs the other, and the best balance |
| `price_of_safety` | Tests a plan against wrong numbers and shows what more certainty costs |
| `replan` | Plans again with as few changes as possible |
| `why_not` | Says what it would cost to decide something else, or what forbids it |
| `convert_model` | Converts between formula text, JSON, LP, MPS and Python |
| `list_examples` | Small models for common situations |
| `submit_job`, `job_status`, `cancel_job` | Queue runs that take minutes or longer. Not available on shared servers |

Clients that support [MCP Apps](https://github.com/modelcontextprotocol/ext-apps) show the result as a card inside the chat, with a map, a schedule or full boxes where that fits. If a model contains a mistake, the reply names the line and the reason, so the assistant can repair it.

## Without MCP

- **Any chat.** “Copy and paste with a chat app” under **Choose an AI** gives you a request for the assistant of your choice. Paste the reply back.
- **HTTP.** `POST /api/convert` reads formula text and `POST /api/solve` solves it. `/openapi.json` has the definitions, and `/llms.txt` explains them to a model.
- **Function calling.** `eiyaopt schema` prints a JSON Schema that you can pass to any API.
