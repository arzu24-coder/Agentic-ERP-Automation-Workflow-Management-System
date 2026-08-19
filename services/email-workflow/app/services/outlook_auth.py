from __future__ import annotations

import httpx

from app.config import Settings


class OutlookConfigurationError(RuntimeError):
    """Raised when Outlook configuration is missing or invalid."""


class OutlookAuthenticationError(RuntimeError):
    """Raised when Microsoft Entra authentication fails."""


class OutlookAuthService:
    """
    Microsoft Entra ID client-credentials authentication for Microsoft Graph.
    """

    def __init__(
        self,
        settings: Settings,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.settings = settings
        self.http_client = http_client

    def validate_configuration(self) -> None:
        required = {
            "OUTLOOK_TENANT_ID": self.settings.outlook_tenant_id,
            "OUTLOOK_CLIENT_ID": self.settings.outlook_client_id,
            "OUTLOOK_CLIENT_SECRET": self.settings.outlook_client_secret,
            "OUTLOOK_USER_EMAIL": self.settings.outlook_user_email,
        }

        missing = [
            name
            for name, value in required.items()
            if not value or not str(value).strip()
        ]

        if missing:
            raise OutlookConfigurationError(
                f"Missing Outlook configuration: {', '.join(missing)}"
            )

    async def get_access_token(self) -> str:
        self.validate_configuration()

        tenant_id = self.settings.outlook_tenant_id

        token_url = (
            f"https://login.microsoftonline.com/"
            f"{tenant_id}/oauth2/v2.0/token"
        )

        payload = {
            "client_id": self.settings.outlook_client_id,
            "client_secret": self.settings.outlook_client_secret,
            "scope": "https://graph.microsoft.com/.default",
            "grant_type": "client_credentials",
        }

        client = self.http_client

        owns_client = client is None

        if client is None:
            client = httpx.AsyncClient(
                timeout=self.settings.outlook_graph_timeout_seconds
            )

        try:
            response = await client.post(
                token_url,
                data=payload,
            )

            if response.status_code >= 400:
                raise OutlookAuthenticationError(
                    "Microsoft Entra authentication failed"
                )

            data = response.json()

            access_token = data.get("access_token")

            if not access_token:
                raise OutlookAuthenticationError(
                    "Microsoft Entra response did not contain an access token"
                )

            return str(access_token)

        except httpx.HTTPError as exc:
            raise OutlookAuthenticationError(
                "Microsoft Entra authentication request failed"
            ) from exc

        except ValueError as exc:
            raise OutlookAuthenticationError(
                "Microsoft Entra returned an invalid response"
            ) from exc

        finally:
            if owns_client:
                await client.aclose()