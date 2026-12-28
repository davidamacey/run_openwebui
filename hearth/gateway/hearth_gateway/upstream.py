"""The only code that talks to llama-swap, static model servers and other services. Every call has an explicit timeout."""

from __future__ import annotations

from typing import Any

import httpx


class UpstreamError(RuntimeError):
    """A call to llama-swap failed; the message is safe to show to a user."""


class Upstream:
    def __init__(
        self,
        swap_url: str,
        api_key: str,
        probe_timeout_s: float,
        video_timeout: httpx.Timeout,
        service_tokens: dict[str, str] | None = None,
    ):
        self._swap = swap_url
        self._headers = {"Authorization": f"Bearer {api_key}"}
        self._probe = httpx.Timeout(probe_timeout_s)
        self._video = video_timeout
        self._tokens = service_tokens or {}
        self._client = httpx.AsyncClient()

    async def aclose(self) -> None:
        await self._client.aclose()

    async def running(self) -> dict[str, str]:
        """llama-swap `/running`: model id -> state (starting, ready, stopping, shutdown)."""
        resp = await self._client.get(
            f"{self._swap}/running", headers=self._headers, timeout=self._probe
        )
        resp.raise_for_status()
        return {item["model"]: item["state"] for item in resp.json().get("running", [])}

    async def swap_listing(self) -> dict[str, str]:
        """llama-swap `/v1/models`: model id -> `loaded` or `unloaded`."""
        resp = await self._client.get(
            f"{self._swap}/v1/models", headers=self._headers, timeout=self._probe
        )
        resp.raise_for_status()
        return {
            m["id"]: (m.get("status") or {}).get("value", "unloaded")
            for m in resp.json().get("data", [])
        }

    async def probe(self, url: str) -> bool:
        try:
            resp = await self._client.get(url, timeout=self._probe)
        except httpx.HTTPError:
            return False
        return resp.status_code < 400

    async def status_of(self, url: str, timeout_s: float) -> int:
        """HTTP status of a GET (redirects not followed); transport errors propagate to the caller."""
        resp = await self._client.get(url, timeout=httpx.Timeout(timeout_s))
        return resp.status_code

    async def key_status(self, url: str, token_env: str) -> int | None:
        """HTTP status of a GET with that service's key: None without a key, 0 when nothing answers."""
        headers = self._service(token_env)
        if not headers:
            return None
        try:
            resp = await self._client.get(url, headers=headers, timeout=self._probe)
        except httpx.HTTPError:
            return 0
        return resp.status_code

    def _service(self, token_env: str | None) -> dict[str, str]:
        """The token of one service only; a service never sees another one's."""
        token = self._tokens.get(token_env or "")
        return {"Authorization": f"Bearer {token}"} if token else {}

    async def fetch_feed(
        self, url: str, token_env: str | None = None
    ) -> list[dict[str, Any]]:
        resp = await self._client.get(
            url, headers=self._service(token_env), timeout=self._probe
        )
        resp.raise_for_status()
        body = resp.json()
        return list(body.get("models", [])) if isinstance(body, dict) else []

    async def open(
        self,
        method: str,
        url: str,
        token_env: str | None,
        timeout_s: float,
        headers: dict[str, str] | None = None,
        params: dict[str, str] | None = None,
        content: bytes | None = None,
    ) -> httpx.Response:
        """A streamed request to a service with its own token; the caller closes the response."""
        request = self._client.build_request(
            method,
            url,
            headers={**(headers or {}), **self._service(token_env)},
            params=params,
            content=content,
            timeout=httpx.Timeout(timeout_s),
        )
        return await self._client.send(request, stream=True)

    async def get_json(self, url: str, token_env: str | None = None) -> Any:
        resp = await self._client.get(
            url, headers=self._service(token_env), timeout=self._probe
        )
        resp.raise_for_status()
        return resp.json()

    async def warm(self, model_id: str) -> None:
        """Ask llama-swap to start the model by requesting its upstream health path."""
        resp = await self._client.get(
            f"{self._swap}/upstream/{model_id}/health",
            headers=self._headers,
            timeout=self._video,
        )
        resp.raise_for_status()

    async def unload(self, model_id: str) -> None:
        resp = await self._client.post(
            f"{self._swap}/api/models/unload/{model_id}",
            headers=self._headers,
            timeout=self._probe,
        )
        resp.raise_for_status()

    async def video_sync(
        self,
        model_id: str,
        fields: dict[str, str],
        reference: tuple[str, bytes, str] | None,
    ) -> bytes:
        """One `/v1/videos/sync` through llama-swap's passthrough; stays open for the whole job."""
        files = {"input_reference": reference} if reference else None
        try:
            resp = await self._client.post(
                f"{self._swap}/upstream/{model_id}/v1/videos/sync",
                headers=self._headers,
                data=fields,
                files=files,
                timeout=self._video,
            )
        except httpx.TimeoutException as err:
            raise UpstreamError("the video model did not finish in time") from err
        except httpx.HTTPError as err:
            raise UpstreamError(
                f"could not reach the video model: {err.__class__.__name__}"
            ) from err
        if resp.status_code >= 400:
            raise UpstreamError(
                f"the video model answered {resp.status_code}: {resp.text[:200]}"
            )
        return resp.content
