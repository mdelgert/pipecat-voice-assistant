# Using the assistant from a phone or another computer

Out of the box only the computer running it can open the page. To use it from
elsewhere you need three things: a **password**, **HTTPS** (browsers give a page
the microphone only over HTTPS, or on `localhost`), and a **network path for the
audio**.

## What travels where

| Traffic | Path |
|---|---|
| Page, sign-in, API, voice setup | HTTP(S) to the server's port, through your proxy |
| Audio and live events | WebRTC: **UDP straight between the browser and this computer** |

A reverse proxy or tunnel therefore makes the page reachable but **does not carry
the voice**. The two devices must also be able to exchange UDP: on the same LAN,
over a VPN such as Tailscale or WireGuard, or through a TURN server.

## 1. Set a password

```bash
scripts/password.sh set      # asks for a username and a password (10+ characters)
scripts/password.sh status
scripts/password.sh remove   # back to this computer only
```

From then on everyone signs in, on this computer too. A sign-in lasts 30 days.
**Sign out** is at the bottom of Settings. Setting a password again signs everyone
out and ends an open voice session within seconds. Five wrong attempts from one
address pause it for up to 15 minutes, and so do fifty from all addresses together
(which never blocks signing in at the computer itself). Restarting the assistant
clears that. A voice session already open when its sign-in expires carries on until
it ends.

The password is stored as a salted scrypt hash in `auth.json`, beside your other
settings, readable by you alone.

**Anyone signed in has everything**: your chats, your settings, and every tool you
have switched on. There is one user and no roles. Use a long password that you use
nowhere else.

## 2a. Tailscale (recommended for road use)

Nothing is opened to the internet, the certificate is real, and the audio goes over
the tailnet. Install Tailscale on this computer and the phone, turn on MagicDNS
and HTTPS certificates in the Tailscale admin console, then:

```bash
sudo tailscale up
sudo tailscale serve --bg --https=443 http://127.0.0.1:7860   # your PORT
tailscale serve status                                        # shows the https address
```

Add that name to `~/.config/pipecat-voice-assistant/config.env` and restart:

```
VOICE_HOSTS=yourmachine.your-tailnet.ts.net
```

```bash
./stop.sh && ./start.sh
```

Open `https://yourmachine.your-tailnet.ts.net/` on the phone and sign in. The
server keeps listening on `127.0.0.1` only. Use `tailscale serve`, **not**
`tailscale funnel`, which publishes the page to the whole internet.

## 2b. Your own HTTPS reverse proxy

The proxy must **pass the original `Host` header**, and its name must be listed in
`VOICE_HOSTS`. Serve it at the root of a name, not under a path.

Caddy does both by default:

```
voice.example.com {
    reverse_proxy 127.0.0.1:7860
}
```

nginx:

```nginx
location / {
    proxy_pass http://127.0.0.1:7860;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
}
```

**Never put a proxy or tunnel in front without a password.** A proxy that rewrites
`Host` and adds no forwarding header looks exactly like this computer.

A proxy on **another machine** needs the server to listen on the network
(`VOICE_HOST`, below), and the traffic between the two is then plain HTTP,
password included: only do that on a network you trust. Set
`FORWARDED_ALLOW_IPS=<proxy address>` in `config.env` so sign-in limits see the
real visitor.

## 2c. Listening on the network

```
VOICE_HOST=0.0.0.0        # or one address of this computer
```

The server refuses to start like this without a password. Over plain
`http://192.168.x.x:7860` you can sign in and type, but **the microphone will not
work**, and the password crosses the network unencrypted. Put HTTPS in front.

## 3. The audio path

- **Same LAN or a VPN** (including Tailscale): nothing more to configure.
- **If it stays on "Connecting"**, a firewall is probably dropping the UDP. With
  ufw, allow your own network only, for example
  `sudo ufw allow from 192.168.1.0/24 to any proto udp`.
- **Over the open internet without a VPN** you need STUN, and on most mobile
  networks a TURN server (such as coturn) that you run or rent:

  ```
  PIPECAT_ICE_SERVERS=[{"urls":"stun:turn.example.com:3478"},{"urls":"turn:turn.example.com:3478","username":"u","credential":"p"}]
  ```

  Both ends use it, so signed-in browsers can see the TURN credential.

## On a phone

- The microphone still starts muted, and is released when the screen locks or you
  switch to another app. Tap it again when you come back.
- One voice session at a time: connecting on the phone ends the one on the
  desktop, which says so.
- The desktop's screen lock mutes and refuses confirmations only for a page opened
  as `localhost`. Opened by any other name or address, even at the desk, it does
  not: mute or disconnect before you leave.
- Keep the screen on while talking; a browser cannot listen in the background.

## Settings

| `config.env` key | Default | Meaning |
|---|---|---|
| `VOICE_HOST` | `127.0.0.1` | Address to listen on |
| `VOICE_HOSTS` | empty | Names the page may be opened by, comma separated |
| `PIPECAT_ICE_SERVERS` | empty | STUN and TURN servers |

`localhost` always works. A bare IP address works once a password is set. Any
other name is refused unless listed, which stops another website from pointing its
own name at your computer.

## Checked and not checked

`tests/run.sh remote` drives a phone-sized Chrome through an HTTPS proxy under a
made-up name: sign-in, a spoken turn over WebRTC, the reply's audio, sign-out and
password change. Browser and server are on the same computer there, so **a real
phone, Safari on iOS, Tailscale and TURN have not been tried**.
