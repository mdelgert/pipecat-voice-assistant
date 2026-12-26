# Using the assistant from a phone or another computer

Out of the box only the computer running it can open the page, with no sign-in.
Everything below is set in **Settings → Access**, on that computer, at
`http://localhost:<port>/client/`.

| You want | Do this |
|---|---|
| Type from another device on your network | Sign-in, then **Let other devices on my network connect** |
| **Talk** from another device | The above or a proxy on this computer, **plus HTTPS** |
| Use an HTTPS reverse proxy | Sign-in, then add its name under **Names used by an HTTPS reverse proxy** |

No particular VPN or network provider is needed.

## The sign-in

One user. Set it in Settings → Access; after that, changing anything there needs the
current password, and can only be done on the computer itself. Everyone, on this
computer too, then signs in, and a sign-in lasts 30 days. **Sign out** is at the
bottom of Settings. A new password signs everyone else out and ends their voice
sessions. **Remove sign-in** closes network access as well.

**Anyone signed in has everything**: chats, settings and every tool you switched on.
Use a long password used nowhere else.

Five wrong attempts from one address, or fifty in all, pause sign-in for up to 15
minutes (the second never blocks the computer itself). Restarting clears it. The
password is stored as a salted scrypt hash in `auth.json`.

Forgot it? On the computer: `scripts/password.sh remove` (Docker:
`docker compose exec voice scripts/password.sh remove`), then restart.

## Network access

Ticking the box makes the server listen on all of this computer's IPv4 addresses
and restarts it. It is refused without a sign-in. Unticking it goes back to this
computer only.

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

Add the proxy's name in Settings → Access. It must pass the original `Host` header,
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

**A proxy on another machine** also needs network access ticked, and points at this
computer's address. The traffic between the two is plain HTTP, password included,
so only across a network you trust. Put `FORWARDED_ALLOW_IPS=<proxy address>` in
`config.env` (Docker: `.env`) so sign-in limits see the real visitor.

**Never put a proxy or tunnel in front without a sign-in.** One that rewrites `Host`
and adds no forwarding header looks exactly like this computer.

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

## Overrides

`VOICE_HOST` (an address to listen on) and `VOICE_HOSTS` (proxy names), in
`config.env` or the environment, win over the page; leave them unset to manage
access in Settings.

## Checked and not checked

`tests/run.sh access` sets this up from the page and uses it at the computer's own
network address. `tests/run.sh remote` drives a phone-sized Chrome through an HTTPS
proxy with a spoken turn; it was also run through nginx and Caddy. Browser and
server were on **one computer**: a second machine, a real phone, iOS Safari, a VPN
and TURN have **not** been tried.
