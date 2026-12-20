from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr


class EosOptions(BaseModel):
    """Connection options read from the Nornir ``extras`` of the ``arista_eos`` connection.

    Unknown keys are rejected, so a misspelled option fails when the connection opens
    instead of being ignored.

    Example inventory entry:

    ```yaml
    leaf1:
      hostname: 192.0.2.10
      connection_options:
        arista_eos:
          extras:
            verify: false
            timeout: 60
    ```
    """

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    transport: Literal["https", "http"] = "https"
    """Protocol used to reach the eAPI endpoint ``/command-api``."""

    verify: bool = True
    """Verify the device's TLS certificate. Ignored when ``transport`` is ``http``."""

    ca_file: str | None = None
    """Path to a PEM bundle of the certificate authorities that signed the device certificates."""

    timeout: float = Field(default=30.0, gt=0)
    """Default time limit, in seconds, for connecting, sending and reading one request."""

    enable_secret: SecretStr | None = None
    """Password sent with the ``enable`` command when a request asks for privileged mode."""
