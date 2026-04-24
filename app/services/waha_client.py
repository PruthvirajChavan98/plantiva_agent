"""WAHA (WhatsApp HTTP API) client — outbound send + inbound media fetch.

Phase 3 uses this to deliver agent replies to WhatsApp users. Phase 4
adds ``download_media`` so voice-note webhooks can fetch the audio
bytes referenced in ``message.media.url``. WAHA is the community
WhatsApp HTTP gateway (``devlikeapro/waha``) running in the same
Docker network as the app.

Auth: ``X-Api-Key`` header (WAHA's only documented outbound mechanism).
Transport: a long-lived ``httpx.AsyncClient`` attached via the app
lifespan. Tests inject a ``httpx.MockTransport``-backed client via the
``client`` kwarg.

Chat-id vs E.164: WAHA identifies chats as ``<country+number>@c.us``
(e.g., ``919876543210@c.us``). Our domain model stores phones in E.164
(``+919876543210``). The ``normalize_phone`` / ``to_waha_chat_id``
helpers convert between the two — every call site that touches a
WhatsApp identifier MUST go through one of them.

Docs: https://waha.devlike.pro/docs/
"""

from __future__ import annotations

import asyncio
from typing import Any
from urllib.parse import urlsplit

import httpx
import structlog

from app.services.transcription import MAX_AUDIO_BYTES, WAHAMediaTooLarge

_DEFAULT_TIMEOUT = 10.0
_DEFAULT_RETRY_DELAY = 0.5  # seconds
_DEFAULT_MAX_RETRIES = 1
_DEFAULT_MEDIA_TIMEOUT = 30.0  # media downloads can be large; generous cap

_logger = structlog.get_logger(__name__)


def normalize_phone(chat_id: str) -> str:
    """Turn a WAHA chat id (``919876543210@c.us``) into E.164 (``+919876543210``).

    Also tolerates bare E.164 input (``+919876543210``) and bare digits
    (``919876543210``). Raises ``ValueError`` on anything that yields no
    digits (empty string, ``@c.us`` with no prefix, etc.).
    """
    candidate = chat_id.split("@", 1)[0] if "@" in chat_id else chat_id
    digits = "".join(c for c in candidate if c.isdigit())
    if not digits:
        msg = f"cannot normalize phone: {chat_id!r}"
        raise ValueError(msg)
    return f"+{digits}"


def to_waha_chat_id(phone: str) -> str:
    """Turn an E.164 phone (``+919876543210``) into a WAHA chat id.

    Strips the ``+`` and any non-digit characters, appends ``@c.us``.
    Raises ``ValueError`` if no digits remain.
    """
    digits = "".join(c for c in phone if c.isdigit())
    if not digits:
        msg = f"cannot convert phone: {phone!r}"
        raise ValueError(msg)
    return f"{digits}@c.us"


class WAHAClient:
    """Async WAHA client — ``sendText``, ``sendLinkPreview``, healthcheck.

    Instantiated once at startup (app lifespan). Callers pass
    ``chat_id`` in WAHA's native format (``<digits>@c.us``) — this
    class does not normalize; use ``to_waha_chat_id`` at the boundary.
    """

    def __init__(
        self,
        base_url: str,
        api_key: str,
        session_name: str,
        *,
        client: httpx.AsyncClient | None = None,
        timeout: float = _DEFAULT_TIMEOUT,
        max_retries: int = _DEFAULT_MAX_RETRIES,
        retry_delay: float = _DEFAULT_RETRY_DELAY,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._session_name = session_name
        self._max_retries = max_retries
        self._retry_delay = retry_delay
        if client is None:
            client = httpx.AsyncClient(
                base_url=self._base_url,
                timeout=httpx.Timeout(timeout, connect=2.0),
                headers={"X-Api-Key": api_key},
                limits=httpx.Limits(
                    max_keepalive_connections=5, max_connections=10,
                ),
            )
        self._client = client

    @property
    def session_name(self) -> str:
        return self._session_name

    async def aclose(self) -> None:
        await self._client.aclose()

    async def send_text(self, chat_id: str, text: str) -> None:
        """Send a plain-text WhatsApp message.

        Retries once on 5xx (configurable). 4xx surfaces immediately —
        typically a malformed chat_id or disabled session, not worth retrying.
        """
        payload: dict[str, Any] = {
            "chatId": chat_id,
            "text": text,
            "session": self._session_name,
        }
        await self._post_with_retry("/api/sendText", payload, op="send_text", chat_id=chat_id)

    async def send_link_preview(
        self, chat_id: str, url: str, title: str,
    ) -> None:
        """Send a WhatsApp message with a link preview card."""
        payload: dict[str, Any] = {
            "chatId": chat_id,
            "url": url,
            "title": title,
            "session": self._session_name,
        }
        await self._post_with_retry(
            "/api/sendLinkPreview", payload, op="send_link_preview", chat_id=chat_id,
        )

    async def healthcheck(self) -> bool:
        """Return True iff WAHA's `/api/sessions` responds 2xx.

        Used by ``/health`` to expose WAHA status. A False result means
        WAHA is unreachable or misconfigured — not that the paired
        WhatsApp account is disconnected (that requires inspecting the
        session payload, out of scope for Phase 3).
        """
        try:
            response = await self._client.get("/api/sessions")
        except httpx.HTTPError:
            return False
        return response.status_code < 500

    async def download_media(self, url: str) -> tuple[bytes, str]:
        """Download a media attachment referenced by a WAHA webhook.

        WAHA's webhook payload contains absolute URLs like
        ``http://waha:3000/api/files/<id>`` — same Docker network, same
        api-key auth. We normalise any absolute URL that matches our
        configured ``base_url`` host to a relative path so the shared
        ``httpx.AsyncClient`` (already bound to ``base_url`` + auth
        header) handles the request. URLs on a different host are
        rejected — defence against a compromised webhook redirecting
        us to an attacker-controlled server.

        Returns ``(content_bytes, mimetype)``. Caps body at
        ``MAX_AUDIO_BYTES`` by streaming the response; raises
        ``WAHAMediaTooLarge`` if the remote exceeds the cap.
        """
        path = self._normalize_media_url(url)
        async with self._client.stream(
            "GET", path, timeout=_DEFAULT_MEDIA_TIMEOUT,
        ) as response:
            response.raise_for_status()
            mimetype = response.headers.get(
                "content-type", "application/octet-stream",
            ).split(";", 1)[0].strip() or "application/octet-stream"

            chunks: list[bytes] = []
            total = 0
            async for chunk in response.aiter_bytes():
                total += len(chunk)
                if total > MAX_AUDIO_BYTES:
                    msg = (
                        f"media at {url!r} exceeds cap "
                        f"{MAX_AUDIO_BYTES} bytes (streamed {total})"
                    )
                    raise WAHAMediaTooLarge(msg)
                chunks.append(chunk)
            return b"".join(chunks), mimetype

    def _normalize_media_url(self, url: str) -> str:
        """Return a path relative to ``self._base_url`` for ``url``.

        - Relative paths (``/api/files/abc``) are returned unchanged.
        - Absolute URLs whose host matches our base URL are stripped
          to the path component.
        - Absolute URLs on a foreign host raise ``ValueError``.
        """
        if not url.startswith(("http://", "https://")):
            return url
        parsed = urlsplit(url)
        base = urlsplit(self._base_url)
        if parsed.netloc != base.netloc:
            msg = (
                f"refusing to download media from foreign host "
                f"{parsed.netloc!r} (expected {base.netloc!r})"
            )
            raise ValueError(msg)
        path = parsed.path or "/"
        if parsed.query:
            path = f"{path}?{parsed.query}"
        return path

    async def _post_with_retry(
        self, path: str, payload: dict[str, Any], *, op: str, chat_id: str,
    ) -> None:
        attempt = 0
        while True:
            try:
                response = await self._client.post(path, json=payload)
            except httpx.HTTPError as exc:
                if attempt >= self._max_retries:
                    _logger.error(
                        "waha.send.error", op=op, chat_id=chat_id, error=str(exc),
                    )
                    raise
                await asyncio.sleep(self._retry_delay)
                attempt += 1
                continue

            if response.status_code < 300:
                return
            if response.status_code >= 500 and attempt < self._max_retries:
                await asyncio.sleep(self._retry_delay)
                attempt += 1
                continue
            # 4xx or exhausted retries on 5xx — raise.
            _logger.error(
                "waha.send.status",
                op=op,
                chat_id=chat_id,
                status=response.status_code,
                body=response.text[:200],
            )
            response.raise_for_status()
            return  # pragma: no cover — raise_for_status already raised
