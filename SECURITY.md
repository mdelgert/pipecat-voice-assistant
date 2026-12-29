# Security

Report a vulnerability privately: on the repository's **Security** tab, choose
**Report a vulnerability**. Please do not open a public issue for it.

Fixes go to the latest `master`.

## Who can reach it

By default the server listens on this computer only. `VOICE_HOST` opens it to other
devices, which get nothing until a password is set and then must sign in. It speaks
plain HTTP: put an HTTPS reverse proxy in front for anything beyond this computer.
Signing in is what protects Settings: a signed-in browser can change models,
instructions, MCP servers and the password without typing it again. From another
device those changes also need HTTPS. Requests from another site's page are refused.
