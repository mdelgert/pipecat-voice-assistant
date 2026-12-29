# Using the assistant from a phone or another computer

The assistant listens on this computer only until you name an address in
`VOICE_HOST` (`0.0.0.0` for every IPv4 interface). **Without a sign-in it serves only
the computer it runs on**, whatever it listens on: everyone else gets `403`. Set the
sign-in in **Settings → Access** on that computer, at
`http://localhost:<port>/client/` (or run `scripts/password.sh set`). Which other
machines can reach the port is then up to your firewall or reverse proxy.

| You want | Do this |
|---|---|
| Type from another device on your network | Set a sign-in and `VOICE_HOST=0.0.0.0`; allow the port in the firewall |
| **Talk** from another device | The same, **plus HTTPS** |
| Use an HTTPS reverse proxy | Set a sign-in; put the proxy's name in `VOICE_HOSTS` (and `VOICE_HOST=0.0.0.0` if the proxy is on another machine) |
| Keep it to this computer even with a sign-in | Nothing: that is the default |

No particular VPN or network provider is needed.

## The sign-in

One user. Set it in Settings → Access. Everyone, on this computer too, then signs
in, and a sign-in lasts 30 days. Being signed in is enough to change anything in
Settings, the sign-in included: the password is not asked for again. **Sign out** is at the
foot of the chat list (☰). A new password signs everyone else out and ends their voice
sessions. **Remove sign-in** leaves only the computer itself able to use it.

**Anyone signed in has everything**: chats, settings, the sign-in itself and every tool of every
enabled server. Sign out on a device others can use.
Use a long password used nowhere else.

Five wrong attempts from one address, or fifty in all, pause sign-in for up to 15
minutes (the second never blocks the computer itself). Restarting clears it. The
password is stored as an Argon2id hash in `auth.json`.

**Updating from an earlier release:** the password stays the same. Its old scrypt
hash is replaced the next time the password is typed, and nobody is signed out.
The old file is kept as `auth.json.scrypt` beside it until the password changes.
**Going back** to a release that only knows scrypt: copy it back over
`auth.json`, or, if there is none, run `scripts/password.sh set` again. Run every
copy that shares these settings on the same release.

Forgot it? On the computer: `scripts/password.sh remove` (Docker:
`docker compose exec voice scripts/password.sh remove`), then restart.

## Changing settings from another device

With a sign-in set, every row below also needs a signed-in browser, and a request
from another site's page is refused.

"Over HTTPS" means TLS ends at the assistant, or at a proxy listed in
`FORWARDED_ALLOW_IPS` that sends `X-Forwarded-Proto` (a proxy on the same computer
is listed already).

| Change | On the computer | Signed in over HTTPS | Signed in over plain HTTP |
|---|---|---|---|
| First username and password | yes | no | no |
| New username or password | yes | yes | no |
| Remove sign-in | yes | no | no |
| Add, edit, switch off or remove an MCP server with an address; its token; its sign-in | yes | yes | no |
| Switch off or remove a server that runs a command | yes | no | no |
| Define a command | in `mcp.json` only | no | no |
| Add, change or remove a model or its key; pick the default; the instructions | yes | yes | no |

Testing a model or a server, and seeing its tools, needs only the sign-in.

## Who can reach it

`VOICE_HOST` sets the address it listens on (default `127.0.0.1`, this computer
only; `0.0.0.0` for every IPv4 interface). If the port is taken on the network it
serves this computer only and says so in the log. The assistant itself speaks plain
HTTP: for other devices, put an HTTPS proxy in front.

**Firewall.** The assistant does not change it. With ufw, for a `192.168.1.0/24`
network and port 7860:

```bash
sudo ufw allow from 192.168.1.0/24 to any port 7860 proto tcp   # the page
sudo ufw allow from 192.168.1.0/24 to any proto udp             # the voice
```

## Why the microphone needs HTTPS

Browsers give a page the microphone only over HTTPS, or on `localhost`. At
`http://192.168.x.x:7860` you can sign in and type, but **not talk**, and the
password crosses your network unencrypted.

## HTTPS reverse proxy

Put the proxy's name in `VOICE_HOSTS` and restart. It must pass the original `Host` header,
port included, and serve at the root of a name, not under a path.

Caddy does this by default (`tls internal` makes its own certificate, which each
device then has to trust):

```
voice.example.com {
    reverse_proxy 127.0.0.1:7860
}
```

nginx:

```nginx
location / {
    proxy_pass http://127.0.0.1:7860;
    proxy_set_header Host $http_host;   # not $host, which drops the port
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
}
```

**A proxy on another machine** points at this computer's address. Without `FORWARDED_ALLOW_IPS` (below) the pages behind it count
as plain HTTP, so nothing in the table above can be changed through it. The traffic between the two is plain HTTP, password included,
so only across a network you trust. Put `FORWARDED_ALLOW_IPS=<proxy address>` in
`config.env` (Docker: `.env`) so sign-in limits see the real visitor.

**Never put a proxy or tunnel in front without a sign-in.** One that rewrites `Host`
and adds no forwarding header looks exactly like this computer.

## Example: a proxy on another machine

The proxy ends HTTPS and forwards plain HTTP to the assistant's computer. Below,
the proxy is `192.168.1.5`, the assistant's computer is `192.168.1.40` and the
name is `voice.example.com`. Use your own.

**1. The sign-in.** Set it in Settings → Access on the assistant's computer
(Docker: `http://localhost:<port>/client/` there too).

**2. The assistant.** Native: `config.env`. Docker: `.env` beside `compose.yaml`.

```
PORT=7862
VOICE_HOST=0.0.0.0
VOICE_HOSTS=voice.example.com
FORWARDED_ALLOW_IPS=192.168.1.5
```

`VOICE_HOSTS` is names only: no `https://`, no port. Then restart (`./stop.sh &&
./start.sh`, or `docker compose up -d`).

**3. The firewall,** on the assistant's computer. Allow only the proxy, one rule
for each port. With ufw:

```bash
sudo ufw allow from 192.168.1.5 to any port 7862 proto tcp comment 'voice proxy'
sudo ufw status | grep 7862
```

Docker's host networking does not get around the firewall, so the container needs
this rule as much as a native install does.

**4. The proxy.** Forward `voice.example.com` to `http://192.168.1.40:7862` (scheme
`http`, not `https`), with a certificate for the name, using the headers shown
above. In Nginx Proxy Manager: a proxy host with that scheme, address and port,
and an SSL certificate with **Force SSL**.

**5. Check it,** from another machine: `curl -sI https://voice.example.com/client/`
answers `401` or `303`. Both mean the server was reached and wants a sign-in.

| Symptom | Likely cause |
|---|---|
| Hangs, then `504` | The firewall drops the proxy: `sudo journalctl -k \| grep 'UFW BLOCK' \| grep DPT=7862` |
| `502` | Nothing listens on that address and port: `ss -ltn` should show `0.0.0.0:7862`, not `127.0.0.1:7862` |
| `403 Forbidden` | The name is not in `VOICE_HOSTS` |
| `403 Set up a sign-in first` | No sign-in on that copy. Native and Docker have separate ones |
| Page works, voice stays on "Connecting" | UDP between the browser and this computer is blocked (below) |

## Keeping it running

For a computer that serves other devices, install the service so that it starts
with the computer, without anyone logging in, and is restarted if it crashes:

```bash
sudo loginctl enable-linger "$USER"      # once
scripts/service.sh enable --boot
```

Run it from a separate checkout of a released commit, not from a folder you work
in: a `git pull` or a client build there changes what is served. Settings the
service needs beyond those in `config.env` go in a drop-in file,
`~/.config/systemd/user/pipecat-voice-assistant.service.d/network.conf`:

```ini
[Service]
Environment="PORT=7861" "VOICE_HOST=0.0.0.0" "VOICE_HOSTS=voice.example.com"
Environment="FORWARDED_ALLOW_IPS=192.168.100.3"
```

The language model must start with the computer too. For Ollama that is
`sudo systemctl enable ollama`, which `install.sh` offers to run. A user service
cannot start a system one, so this has to be done once with `sudo`.

To check it, `systemctl --user kill -s KILL pipecat-voice-assistant.service`,
wait, and see that `systemctl --user status` shows it running again. After a
reboot, open the page from another device before logging in on the computer.

To undo it, `scripts/service.sh disable`, and remove the drop-in file.

## Signing in to an MCP server from a phone or through a proxy

From a phone or through a proxy, starting a sign-in needs HTTPS and your current
password, typed at the top of Settings → MCP servers. Signing in involves two
addresses:

| Address | Comes from | What you set |
|---|---|---|
| **Where you come back to** (the callback) | The address the page is open at, for example `https://voice.example.com` or `http://localhost:7860` | Nothing more than above: the proxy's name in Settings → Access or `VOICE_HOSTS`, with the original `Host` passed on |
| **The approval page** | The MCP server itself | Nothing here: it must be an address your browser can open |

The callback is only ever built from a name you allowed. `Host` and `Origin` must
agree, and `X-Forwarded-Host` and `Forwarded` are ignored.

A server on this computer, such as `http://127.0.0.1:3773/mcp`, puts its approval
page on `127.0.0.1` too, which a phone cannot open. **Sign in once on the computer
running the assistant,** at `http://127.0.0.1:<port>/client/`. The assistant keeps
the sign-in, so your phone uses it through the proxy. Sign in again there when it
expires. To sign in from the phone instead, the MCP server itself would need an
HTTPS address the phone can reach; think about what that exposes first.

## One voice session at a time

Only one voice session at a time has been observed. Each server is written to work
that way: a newer page takes over, and the older one says "Voice was connected from
another window or device." **Whether that is the cause of what was observed has not
been verified.** Native and Docker copies are separate servers.

## The voice path

| Traffic | Path |
|---|---|
| Page, sign-in, API, voice setup | HTTP(S), through your proxy if you have one |
| Audio and live events | WebRTC: **UDP straight between the browser and this computer** |

A proxy therefore does **not** carry the voice. The two devices must be able to
exchange UDP: the same network, a VPN of your choice, or a TURN server. If it stays
on "Connecting", a firewall is usually dropping the UDP. Across the open internet
without a VPN, set STUN and TURN servers in `config.env`; signed-in browsers can
then see the TURN credential:

```
PIPECAT_ICE_SERVERS=[{"urls":"turn:turn.example.com:3478","username":"u","credential":"p"}]
```

## On a phone

- The microphone starts muted and is released when the screen locks or you switch
  apps.
- One voice session at a time: a new one ends the old one, which says so.
- The desktop's screen lock mutes only a page opened as `localhost`.

## Settings kept in files

`VOICE_HOST` (the address to listen on) and `VOICE_HOSTS` (proxy names) go in
`config.env` or the environment; the page has no controls for them.

**Updating from an earlier release:** "Let other devices on my network connect" is
no longer read. If it was ticked, set `VOICE_HOST=0.0.0.0`. Proxy names saved from
the page are still accepted until the sign-in is removed; move them to
`VOICE_HOSTS`.

## Checked and not checked

`tests/run.sh access` sets this up from the page and uses it at the computer's own
network address. `tests/run.sh remote` drives a phone-sized Chrome through an HTTPS
proxy with a spoken turn; it was also run through nginx and Caddy. Browser and
server were on **one computer**: a second machine, a real phone, iOS Safari, a VPN
and TURN have **not** been tried.
