"""Tests for ``WAHAClient.download_media`` — phase 4 inbound media fetch."""

from __future__ import annotations

import httpx
import pytest

from app.services.transcription import MAX_AUDIO_BYTES, WAHAMediaTooLarge
from app.services.waha_client import WAHAClient


def _client_with_handler(
    handler: httpx._transports.mock._MockTransportHandler,  # type: ignore[name-defined]
    *,
    base_url: str = "http://waha:3000",
) -> WAHAClient:
    transport = httpx.MockTransport(handler)
    async_client = httpx.AsyncClient(
        transport=transport,
        base_url=base_url,
        headers={"X-Api-Key": "test-key"},
    )
    return WAHAClient(
        base_url=base_url,
        api_key="test-key",
        session_name="default",
        client=async_client,
        retry_delay=0.0,
    )


class TestDownloadMedia:
    async def test_relative_path_returns_bytes_and_mimetype(self) -> None:
        captured: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            captured.append(request)
            return httpx.Response(
                200, content=b"\x00\x01\x02",
                headers={"Content-Type": "audio/ogg; codecs=opus"},
            )

        client = _client_with_handler(handler)
        body, mimetype = await client.download_media("/api/files/abc123")
        assert body == b"\x00\x01\x02"
        assert mimetype == "audio/ogg"  # codec param stripped
        assert captured[0].url.path == "/api/files/abc123"
        assert captured[0].headers.get("x-api-key") == "test-key"

    async def test_absolute_same_host_normalized_to_path(self) -> None:
        captured: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            captured.append(request)
            return httpx.Response(
                200, content=b"abc",
                headers={"Content-Type": "audio/mp4"},
            )

        client = _client_with_handler(handler)
        body, mimetype = await client.download_media(
            "http://waha:3000/api/files/abc123?token=xyz",
        )
        assert body == b"abc"
        assert mimetype == "audio/mp4"
        assert captured[0].url.path == "/api/files/abc123"
        assert captured[0].url.query == b"token=xyz"

    async def test_absolute_foreign_host_rejected(self) -> None:
        client = _client_with_handler(
            lambda _r: httpx.Response(200, content=b""),
        )
        with pytest.raises(ValueError, match="foreign host"):
            await client.download_media("http://evil.example.com/file")

    async def test_size_cap_rejects_oversize_stream(self) -> None:
        """Simulate a large response — client must raise before buffering it all."""
        oversize = MAX_AUDIO_BYTES + 1024

        def handler(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200, content=b"x" * oversize,
                headers={"Content-Type": "audio/ogg"},
            )

        client = _client_with_handler(handler)
        with pytest.raises(WAHAMediaTooLarge):
            await client.download_media("/api/files/big")

    async def test_missing_content_type_defaults(self) -> None:
        client = _client_with_handler(
            lambda _r: httpx.Response(200, content=b"x"),
        )
        _, mimetype = await client.download_media("/api/files/unknown")
        assert mimetype == "application/octet-stream"

    async def test_5xx_raises_http_error(self) -> None:
        client = _client_with_handler(
            lambda _r: httpx.Response(503, text="down"),
        )
        with pytest.raises(httpx.HTTPStatusError):
            await client.download_media("/api/files/boom")
