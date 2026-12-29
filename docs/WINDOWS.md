# Windows

Needs Windows 11, or Windows 10 version 21H2 or newer, an **NVIDIA** graphics card
with its [normal Windows driver](https://www.nvidia.com/drivers), and about 25 GB of
disk. AMD cards work [on Linux only](DOCKER.md#amd-rocm).

## Install

Open **PowerShell** from the Start menu (not as administrator) and paste:

```powershell
irm https://raw.githubusercontent.com/mdelgert/pipecat-voice-assistant/master/scripts/get-windows.ps1 | iex
```

[`scripts/get-windows.ps1`](../scripts/get-windows.ps1) asks once, then:

1. Installs or updates WSL 2, the part of Windows that runs Linux, if needed. Windows
   asks for administrator rights. After a first install, **restart and paste the same
   command again**.
2. Makes an Ubuntu of its own named `pipecat-voice-assistant`. Any other Linux you have
   in WSL is left alone.
3. Runs the [Linux installer](DOCKER.md#install-from-the-published-image) in it, which
   installs Docker Engine and NVIDIA's toolkit and starts the app and a language model.
4. Adds shortcuts and opens the page.

Docker Desktop is not needed. If you have it, it is not used: it cannot give the app
the network that voice needs.

With options:

```powershell
& ([scriptblock]::Create((irm https://raw.githubusercontent.com/mdelgert/pipecat-voice-assistant/master/scripts/get-windows.ps1))) -Port 7870 -Location D:\voice
```

| Option | Effect |
|---|---|
| `-Port N` | The port (default 7860, or the next free one) |
| `-Location D:\voice` | Where the Ubuntu disk goes, on the first install |
| `-Tag 2.2.0` | A version instead of `latest`; it stays on later runs |
| `-NoOllama` | Set up no language model; add one in Settings |
| `-Yes` | Do not ask |
| `-NoOpen` | Do not open the page |

## Everyday

| To | Do |
|---|---|
| Start, also after restarting Windows | The **Voice Assistant** shortcut |
| Stop and free the graphics card | **Stop Voice Assistant** in the Start menu |
| Update | Paste the install command again; chats and settings stay |
| See the log | `wsl -d pipecat-voice-assistant -u root --cd /root/pipecat-voice-assistant-docker docker compose logs -f voice` |

The [everyday Docker commands](DOCKER.md#everyday) work in that folder too.

**Remove it**, with its settings, keys, chats and models. This cannot be undone:

```powershell
wsl --unregister pipecat-voice-assistant
```

Then delete the shortcuts and `%LOCALAPPDATA%\pipecat-voice-assistant`.

## If something is wrong

- **"Virtualization" in an error:** turn on virtualization (Intel VT-x or AMD-V) in the
  computer's BIOS.
- **The page opens but does not connect:** WSL may use mirrored networking. Look in
  `%USERPROFILE%\.wslconfig` for `networkingMode=mirrored`; remove that line, or add
  `hostAddressLoopback=true` under `[experimental]`. Then run `wsl --shutdown`, which
  stops every Linux in WSL, and start again.
- **A model server or MCP server on Windows itself:** `localhost` in the app means its
  Ubuntu, not Windows, so it does not reach one there.
- **Other devices** cannot reach it: WSL is private to this computer.
