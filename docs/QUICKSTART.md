# Quick start

**New here? Paste this and follow the questions.** It works out the rest and opens
the page ([details](DOCKER.md#install-from-the-published-image)):

```bash
bash -c "$(curl -fsSL https://raw.githubusercontent.com/mdelgert/pipecat-voice-assistant/master/scripts/get-docker.sh)"
```

On Windows with an NVIDIA card, see [Windows](WINDOWS.md).

This page is the command reference for a copy of the source code. Two ways to run it. They keep **separate** settings and chats, and two copies need
two ports. Both need Linux, an NVIDIA GPU and driver, and a language model (Ollama
by default). For an AMD GPU, use [Docker with `compose.amd.yaml`](DOCKER.md#amd-rocm).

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

For NVIDIA. Also needs the NVIDIA Container Toolkit ([details](DOCKER.md)). Run these in the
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
**Settings → Access**: set a username and password, and **Save sign-in**. Then set
`VOICE_HOST=0.0.0.0` (in `config.env`; Docker: `.env`) and restart: by default the
assistant listens on this computer only. Without a sign-in it turns everyone else
away, whatever it listens on.

A firewall may also have to allow the port, and a remote **microphone** needs
HTTPS. See [remote access](REMOTE_ACCESS.md).

## Behind a proxy on another machine, with UFW

For an HTTPS proxy on a different computer from the assistant. In this example the
proxy is `192.168.1.5`, the assistant's computer is `192.168.1.40`, the port is
`7862` and the name is `voice.example.com`. Use your own.

**1. Set a sign-in** in **Settings → Access**, at `http://localhost:7862/client/` on
the assistant's computer.

**2. Tell the server about the proxy.** Docker: in `.env` beside
`compose.yaml`. Native: in `~/.config/pipecat-voice-assistant/config.env`.

```
PORT=7862
VOICE_HOST=0.0.0.0
VOICE_HOSTS=voice.example.com
FORWARDED_ALLOW_IPS=192.168.1.5
```

Restart with `docker compose up -d`, or `./stop.sh && ./start.sh`.

**3. Open the port to the proxy only,** on the assistant's computer:

```bash
sudo ufw status numbered      # note what is there now
sudo ufw allow from 192.168.1.5 to any port 7862 proto tcp comment 'voice proxy'
```

**4. Point the proxy** at `http://192.168.1.40:7862` (`http`, not `https`), with a
certificate for the name. [Proxy settings](REMOTE_ACCESS.md#https-reverse-proxy).

**5. Verify.**

```bash
sudo ufw status | grep 7862                                  # one rule, from the proxy only
ss -ltn | grep 7862                                          # 0.0.0.0:7862, not 127.0.0.1:7862
curl -s -o /dev/null -w '%{http_code}\n' https://voice.example.com/client/            # 303
curl -s -o /dev/null -w '%{http_code}\n' https://voice.example.com/api/chats          # 401
```

Then open the page from another device, sign in and try a spoken turn: the checks
above do not test the voice. A `504` means the firewall is still dropping the
proxy; [other symptoms](REMOTE_ACCESS.md#example-a-proxy-on-another-machine).

**Roll back.** This removes only that rule:

```bash
sudo ufw delete allow from 192.168.1.5 to any port 7862 proto tcp
```

To stop serving the proxy too, remove the `VOICE_HOSTS` and `FORWARDED_ALLOW_IPS`
lines, remove `VOICE_HOST` too, and restart.

**With Docker:**

- `compose.yaml` uses host networking, so UFW applies to the container and the
  rule is needed. There is no `ports:` entry to add.
- If you change it to published ports (`ports:` or `docker run -p`), Docker writes
  its own firewall rules and **UFW no longer restricts that port**.
- The container has its own sign-in and settings, separate from a native install.
  Each needs its own port and its own rule.
- Without a sign-in the container answers only this computer; a proxy gets
  `403 Set up a sign-in first`.
