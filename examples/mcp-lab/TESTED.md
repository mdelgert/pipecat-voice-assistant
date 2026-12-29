# What was tested

On 2026-12-29, on Linux with an NVIDIA RTX 5080 shared with other work, Docker 29.10.1 and
Compose 5.8.1. No person spoke or clicked: the voice was synthesized speech fed to Chrome as
its microphone, and a script clicked. **A manual check by voice has not been done.**

| Part | Version |
|---|---|
| Docker Agent | `docker/docker-agent:1.174.0` |
| Search tool | `mcp/duckduckgo@sha256:5617c4c6…` (duckduckgo-mcp-server 0.5.0) |
| Ollama and model | `ollama/ollama:0.40.26`, `qwen3.5:4b`, 16384 tokens of context |
| MCP Everything | built from tag `v2.10.0`; it reports itself as 2.5.1 |
| Assistant | `1ecea84`; for elicitation, that plus the unmerged elicitation work |

"Client" is a script using the MCP library. "App" is the whole assistant: Whisper, its own
`qwen3.5:4b`, the page and its MCP connection.

| Check | Client | App |
|---|---|---|
| Initialize and list tools | Pass, all three | Pass, all three |
| No token on an agent | Pass, HTTP 401 | – |
| Research: latest news | Pass, 4 of 4 with the present kind of instructions, 36 to 60 s: stories of the same day with dates and addresses | Spoken: failed with the first instructions (blocked search), passed later, 74 s. The reply left out dates and addresses, also when asked for them |
| Research: other questions | 2 of 3 with the present instructions, 21 to 23 s: the newest Python, right by python.org, but without the address. The newest Docker Engine hit the step limit | Failed with earlier instructions: a vague answer with no source. Not repeated since |
| Search by DuckDuckGo | Every search was refused with HTTP 202 | – |
| Bug team: delegate, fix, test | Pass, 135 s. File and tests checked separately. No test was added | Spoken: fixed, 200 s. A pause split it in two requests; the second was cut off at 300 s (#48) |
| Agent's policy refuses `rm` | Pass, the file was still there | The file was still there; the reply wrongly said it would delete it |
| Deny in the assistant (`1ecea84`) | – | Pass, the agent never got the request |
| Elicitation form: accept, decline, cancel | Pass | Pass, typed |
| Elicitation link | Pass (accept) | Pass (decline) |
| Two questions in a row | Pass: accept, decline, cancel | Not tested |
| Client without elicitation | Pass: those tools are not offered | – |
| Progress | Pass, 3 of 3 notices | Not shown by the assistant |
| Slow call, 8 s | – | Pass |
| Docker Agent: elicitation or progress | Not supported, from its source code (`pkg/mcp/server.go`) | – |

From inside the bug team's container: the internet, T3 Code, the assistant and this computer's
Ollama could not be reached; its SSH port could. `agent.yaml` could not be written, and there is
no Docker socket.

**Not tested:** another Ollama through `host.docker.internal`, `gemma4:12b` as the agents' model,
AMD or no GPU, and Docker Desktop.
