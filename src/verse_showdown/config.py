from urllib.parse import urlsplit

from pydantic import IPvAnyAddress, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="VERSE_", extra="ignore", env_ignore_empty=True)

    database_url: SecretStr
    redis_url: SecretStr
    session_secret: SecretStr
    origin: str = "http://localhost:8000"
    trusted_proxy_ip: IPvAnyAddress | None = None
    oidc_issuer: str | None = None
    oidc_client_id: str | None = None
    oidc_client_secret: SecretStr | None = None
    esv_api_key: SecretStr | None = None
    esv_copyright_notice: str = ""

    @model_validator(mode="after")
    def validate_configuration(self) -> Settings:
        """Validate the application origin, signing secret, and provider settings.

        Returns:
            The validated settings instance.

        Raises:
            ValueError: If an origin, credential set, or required copyright notice is invalid.
        """
        origin = urlsplit(self.origin)
        if (
            origin.scheme not in {"http", "https"}
            or not origin.hostname
            or "*" in origin.hostname
            or origin.username is not None
            or origin.path
            or origin.query
            or origin.fragment
            or origin.netloc != origin.netloc.lower()
            or origin.port == 0
        ):
            raise ValueError("VERSE_ORIGIN must be an exact browser origin with no trailing slash")
        if origin.scheme == "http" and origin.hostname not in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError("HTTPS is required outside loopback development")
        if len(self.session_secret.get_secret_value()) < 32:
            raise ValueError("VERSE_SESSION_SECRET must contain at least 32 characters")
        oidc_fields = (self.oidc_issuer, self.oidc_client_id, self.oidc_client_secret)
        if any(oidc_fields) and not all(oidc_fields):
            raise ValueError("Configure all three OIDC settings together")
        if self.oidc_issuer:
            issuer = urlsplit(self.oidc_issuer)
            if (
                issuer.scheme != "https"
                or not issuer.hostname
                or issuer.username is not None
                or issuer.query
                or issuer.fragment
            ):
                raise ValueError("VERSE_OIDC_ISSUER must be an HTTPS issuer URL")
        if self.esv_api_key is not None and not self.esv_copyright_notice.strip():
            raise ValueError("Set VERSE_ESV_COPYRIGHT_NOTICE to Crossway's required notice")
        return self

    @property
    def allowed_hosts(self) -> list[str]:
        if not self.secure_cookies:
            return ["localhost", "127.0.0.1", "[::1]"]
        hostname = urlsplit(self.origin).hostname
        return [f"[{hostname}]" if ":" in hostname else hostname]

    @property
    def secure_cookies(self) -> bool:
        """Report whether the configured origin uses HTTPS.

        Returns:
            True when cookies should have the Secure attribute.
        """
        return self.origin.startswith("https://")
