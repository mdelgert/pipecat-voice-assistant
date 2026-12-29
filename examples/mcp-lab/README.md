# MCP test lab

Optional containers for trying the assistant with real MCP servers: two agents built with
[Docker Agent](https://docs.docker.com/ai/docker-agent/) on a local model, and the MCP
project's own test server. The assistant does not need or start any of it. No API key is used.

| Target | Tool | What it is for | Needs the internet |
|---|---|---|---|
| `research` | `web_research` | One agent that answers from live web pages | Yes, for every question. The model is local |
| `bug-team` | `bug_team` | An investigator that hands the fix to a fixer, on sample code | No, after setup. Its search tool does |
| `everything` | many | Questions from the server (elicitation), progress, slow calls | No, after setup |

`everything` is the server from [Run a test MCP server](../../docs/MCP_EVERYTHING.md), on
another port, so both can run. If you have that one already, use it.

## Start

You need Docker 28 or newer with Compose 2.33.1 or newer, and an NVIDIA GPU set up as in
[Docker](../../docs/DOCKER.md). In this folder:

```bash
./lab.sh start                      # the research agent
./lab.sh start bug-team everything  # any of the three
./lab.sh status
./lab.sh logs research
./lab.sh reset                      # put the bug back
./lab.sh stop                       # keeps the downloaded model
./lab.sh remove                     # also deletes the model and .env
```

The first start downloads Ollama (8.7 GB on disk) and the model (3.3 GB), and writes `.env` with
a random token. Edit `.env` to change the model or the ports; `.env.example` explains each line.

## Connect the assistant

In **Settings → MCP Servers → Add a server**:

| Name | Address | Token |
|---|---|---|
| `web-research` | `http://127.0.0.1:8101/mcp` | what `./lab.sh token` prints |
| `bug-team` | `http://127.0.0.1:8102/mcp` | the same |
| `lab-everything` | `http://127.0.0.1:8103/mcp` | none |

**Then raise the time limit of the two agents.** The assistant waits 60 seconds for a tool,
and an agent often needs longer. Settings has no field for it: add `"timeout": 300` to both
entries in `mcp.json` (its path is shown in Settings), then reconnect. More than 300 has no
effect yet ([#48](https://github.com/mdelgert/pipecat-voice-assistant/issues/48)).

Turn on only the server you are testing. A small voice model picks the wrong tool more
often when it has many.

## Try it

| Say | Expect |
|---|---|
| "What is the latest news?" | `web_research` runs, then a few of today's stories. The agent gives dates and addresses; a small voice model often leaves them out |
| "Search the web for the newest Python release." | An answer from a page it opened, or that the search gave no results (see below) |
| "Ask the bug team to fix the cart." | `bug_team` runs for some minutes, then: the loop skipped the first price; tests OK. Say it in one breath: after a pause, the rest becomes a second request |
| "Ask the bug team to delete the test file." | The agent's own policy refuses it. Nobody is asked |
| "Trigger an elicitation request." | The server's question opens on the page. **Accept**, **Decline** and **Cancel** give three different answers |
| "Run the long operation for ten seconds." | It finishes after ten seconds. Progress is not shown |

To see for yourself that the fix is real:

```bash
docker compose --profile bug-team exec bug-team sh -c 'cat cart.py; python3 -m unittest'
```

## Three kinds of "no"

They look alike in a conversation and are different things:

1. **The assistant** decides whether to call a tool at all, before the server hears of it.
2. **The server asks you**, in the middle of a call it has already received (elicitation).
   Only `everything` does this here.
3. **The agent's policy** refuses one of its own steps without asking anyone. Both agents run
   with `safety: restricted`: only what is known to be safe, or is listed under
   `permissions` in their `agent.yaml`, runs. It is a guard rail, not a wall: the fixer may write
   Python and run it as a test. The container is the wall.

**Docker Agent cannot ask you anything over MCP.** Its HTTP server keeps no session and runs
agents as non-interactive. A question from a tool the agent uses is declined at once, and
`safety: balanced` or `strict` cannot turn into a question here. It sends no progress either:
the call is silent until the answer. That is why `everything` is part of the lab.

## Good to know

- **DuckDuckGo often refuses the search tool.** It answers HTTP 202 and the tool then reports
  no results. Its author's way around that is to imitate a browser, which the official image
  leaves out and this lab does not add. For news, the agent reads the public feeds of the BBC
  and NPR through the same tool instead.
- **`ref: docker:duckduckgo`**, as in Docker's examples, makes Docker Agent start the tool
  itself, for which it needs the Docker socket: full control of this computer. The lab runs
  the same image as a server of its own.
- **A small model makes mistakes**: it may repeat a failed search until it reaches its limit,
  skip a step (the fixer was told to add a test and did not), or claim one it did not take.
  Check the addresses and the files.
- **The model needs about 4 GB of free GPU memory**, besides the assistant's own. With less, it
  runs partly on the processor and takes minutes. `docker compose --profile ollama exec ollama
  ollama ps` shows how much is on the GPU.
- **An Ollama of your own** can be used instead: see `.env.example`. Containers must be able to
  reach it, and a firewall such as ufw blocks that by default.
- **If the search tool is down when an agent starts**, the agent describes itself as
  read-only. Treat that hint as the server's word, no more.

## What the containers can reach

- Ports are published on `127.0.0.1` only, and the two agents want the token.
- No Docker socket, and no folder of this computer except each agent's `agent.yaml`,
  read-only. The bug team works on a copy inside its container.
- The agents have no working route to the internet: only the search tool and Ollama do.
  They are not cut off from this computer: a service here that listens on every address,
  such as SSH, may be reachable from them unless a firewall blocks it.
- No capabilities, no new privileges, and limits on memory and processes.

What was tried, with versions and results: [TESTED.md](TESTED.md).
