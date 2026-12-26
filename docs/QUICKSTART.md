# Quick start

Two ways to run it. They keep **separate** settings and chats, and two copies need
two ports. Both need Linux, an NVIDIA GPU and driver, and a language model (Ollama
by default).

## Native

Run these in the project folder.

| Task | Command |
|---|---|
| Install and build | `./install.sh` |
| Start | `./start.sh` |
| Stop | `./stop.sh` |
| Restart | `./stop.sh && ./start.sh` |
| Status | `curl -s -o /dev/null -w '%{http_code}\n' http://localhost:7860/client/` (200, or 303 with a sign-in) |
| Log | `tail -f logs/bot.log` |
| Update | `./update.sh` |

**URL:** <http://localhost:7860/client/>. Another port: put `PORT=7861` before
`./start.sh` (and in the status URL), or save it in
`~/.config/pipecat-voice-assistant/config.env`.

To start at login instead: `./scripts/service.sh enable`, then
`systemctl --user start|stop|restart|status pipecat-voice-assistant`.

## Docker Compose

Also needs the NVIDIA Container Toolkit ([details](DOCKER.md)). Run these in the
project folder.

| Task | Command |
|---|---|
| Build and start | `docker compose up -d --build` |
| Start | `docker compose up -d` |
| Stop | `docker compose stop` |
| Restart | `docker compose restart voice` |
| Status | `docker compose ps` (wait for `healthy`) |
| Log | `docker compose logs -f voice` |
| Update | `git pull --ff-only && docker compose up -d --build` |

**URL:** <http://localhost:7860/client/>. Another port: a `.env` file beside
`compose.yaml` holding `PORT=7862`. The first start downloads 1.9 GB of speech
models.

## Configuration

Nothing is required to use it on this computer: no account, no password.

To let other devices in, open the page **on this computer**, then
**Settings → Access**:

1. Set a username and password. **Save sign-in.**
2. Tick **Let other devices on my network connect.** Enter the password. **Save
   network access.** It restarts itself and shows the network address.

A firewall may also have to allow the port, and a remote **microphone** needs
HTTPS. See [remote access](REMOTE_ACCESS.md).
