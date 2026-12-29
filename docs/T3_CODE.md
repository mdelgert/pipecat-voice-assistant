# Connect T3 Code

Talk to your [T3 Code](https://github.com/pingdotgg/t3code) threads: ask what is
running, hear what an agent answered, or send one its next message. T3 Code has its
own MCP server, and the assistant connects to it like any other. T3's side is
described in its guide, **[Outside agents](https://github.com/pingdotgg/t3code/blob/main/docs/user/outside-agents.md)**.

## Set it up

1. **Copy T3's MCP address.** In T3 Code, open **Settings → Sharing & access** and
   copy **MCP URL**, or run `t3 mcp url` on the computer T3 runs on. It ends in
   `/mcp`.
2. **Add it here.** In the assistant, open **Settings → MCP Servers → Add a
   server**, name it `t3` and paste the address.
3. **Sign in.** Press **Sign in**. T3's page opens: approve it and choose what the
   assistant may do.

   | T3 permission | The assistant can |
   |---|---|
   | **Read only** (start with this) | List and read projects and threads |
   | **Supervised** to **Full access** | Also start, message and stop threads |

4. **Try it.** Ask "What are my latest T3 threads?"

## Which address works

| T3's address | Works |
|---|---|
| `http://localhost:…/mcp` or `http://127.0.0.1:…/mcp` | When both run on the same computer, in Docker too. Sign in from a browser on that computer, with the assistant open at `http://127.0.0.1:7860/client/` |
| `https://…/mcp`, such as a [T3 Connect](https://github.com/pingdotgg/t3code/blob/main/docs/user/remote-access.md) address | From any computer |
| `http://` with a network address | No: neither side allows a sign-in over it |

## Good to know

- No call waits for a click in the assistant. With more than **Read only**, a call
  can start an agent that changes files on T3's computer, and a small model can
  make one you did not mean. Choose **Read only** unless you need more.
- When T3 asks you something, such as whether to run a repository's push hooks, the
  question appears on screen. This has been tried with a stand-in server, not with T3.
- T3 offers many tools, which slows a small local model and can confuse it. If the
  answers are poor, choose a larger model for that chat, or turn off **Enabled** for
  T3 when you are not using it.
- T3 ends the sign-in after 30 days; press **Sign in again**. To end it yourself, use
  **Sign out of t3** here, or revoke it in T3's **Settings → Sharing & access**.
