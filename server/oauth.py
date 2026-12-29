"""Signing in to MCP servers that use OAuth, through the MCP library.

The browser goes to the server's sign-in page and comes back to this one. Tokens
are kept in a private folder beside the other settings and never reach the page.
"""

from mcp.client.oauth import (
    AuthorizationFailedError,
    AuthorizationRequiredError,
    FileOAuthStore,
    OAuthApp,
    OAuthError,
    OAuthUnavailableError,
)

from mcp_config import ConfigError, SignInUnreachable, unencrypted
from settings import config_dir

CALLBACK = "/api/oauth/{issuer_hash}/callback"
USER = "local"  # there is one user
NEEDS_HTTPS = "Signing in to this server needs an https address. A token can be used instead"


class OAuth:
    def __init__(self, folder=None):
        self._folder = folder or config_dir() / "oauth"
        self._app = None

    @property
    def app(self) -> OAuthApp:
        if not self._app:
            self._folder.mkdir(parents=True, exist_ok=True, mode=0o700)
            self._app = OAuthApp(
                "Voice assistant", store=FileOAuthStore(self._folder, encryption_key=None))
        return self._app

    def _auth(self, url: str):
        return self.app.auth(url, user_id=USER)

    async def start(self, url: str, origin: str, session_id: str, data: dict) -> str:
        """The address to send the user's browser to."""
        if unencrypted(url):  # the library refuses it too, without saying why
            raise ConfigError(NEEDS_HTTPS)
        try:
            request = await self._auth(url).start_authorization(
                session_id=session_id, data=data, redirect_uri=origin + CALLBACK)
        except OAuthUnavailableError:
            raise ConfigError("The sign-in service could not be reached") from None
        except (OAuthError, ValueError) as error:
            raise ConfigError(f"This server's sign-in could not be started "
                              f"({type(error).__name__})") from None
        return request.url

    async def finish(self, callback_url: str, session_id: str) -> dict:
        """Store the tokens; the data given to start()."""
        try:
            done = await self.app.finish_authorization(
                callback_url, user_id=USER, session_id=session_id)
        except (AuthorizationFailedError, OAuthError) as error:
            raise ConfigError("Sign-in did not finish. Start it again from Settings.") from error
        return dict(done.data)

    async def token(self, url: str) -> str:
        """A current access token, refreshed if need be; '' if the user must sign in."""
        try:
            return await self._auth(url).get_access_token()
        except OAuthUnavailableError:
            raise SignInUnreachable("The sign-in service could not be reached") from None
        except (AuthorizationRequiredError, OAuthError, ValueError):
            return ""

    async def forget(self, url: str) -> None:
        try:
            await self._auth(url).delete_tokens()
        except (OAuthError, ValueError):
            pass
