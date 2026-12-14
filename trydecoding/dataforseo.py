"""Minimal DataForSEO client for the ChatGPT LLM Scraper (standard queue: task_post -> tasks_ready -> task_get).

Docs: https://docs.dataforseo.com/v3/ai_optimization/chat_gpt/llm_scraper/task_post/
Auth: HTTP Basic with the API login/password from the macOS Keychain.
"""
from __future__ import annotations

import time

import httpx

from . import config, creds

PENDING_CODES = {40601, 40602}  # "Task Handed." / "Task in Queue."


class AuthError(SystemExit):
    pass


class DataForSEO:
    def __init__(self, timeout: float = 60.0):
        s = config.load()
        self.base = s["dataforseo"]["base_url"].rstrip("/")
        self.endpoint = s["dataforseo"]["endpoint"].strip("/")
        login, password = creds.get()
        self.http = httpx.Client(auth=(login, password), timeout=timeout,
                                 headers={"Content-Type": "application/json"})
        self._last_ready = 0.0

    def _req(self, method: str, path: str, **kw) -> dict:
        url = f"{self.base}/{path.lstrip('/')}"
        for attempt in range(4):
            try:
                r = self.http.request(method, url, **kw)
                if r.status_code == 401:
                    raise AuthError(
                        "DataForSEO rejected the login (401). Use the API login and API password from "
                        "https://app.dataforseo.com/api-access (the API password is not your account password), "
                        "then run:  uv run trydecoding creds set   and check with:  uv run trydecoding check-api")
                if r.status_code in (429, 500, 502, 503, 504):
                    raise httpx.HTTPStatusError("retryable", request=r.request, response=r)
                r.raise_for_status()
                body = r.json()
                if body.get("status_code") != 20000:
                    raise RuntimeError(f"DataForSEO error {body.get('status_code')}: {body.get('status_message')}")
                return body
            except (httpx.TransportError, httpx.HTTPStatusError):
                if attempt == 3:
                    raise
                time.sleep(2 ** attempt * 5)
        raise RuntimeError("unreachable")

    # --- free reference endpoints ---
    def locations(self) -> list[dict]:
        return self._req("GET", f"{self.endpoint}/locations")["tasks"][0]["result"] or []

    def languages(self) -> list[dict]:
        return self._req("GET", f"{self.endpoint}/languages")["tasks"][0]["result"] or []

    # --- standard queue ---
    def task_post(self, tasks: list[dict]) -> list[dict]:
        assert len(tasks) <= 100, "DataForSEO accepts at most 100 tasks per POST"
        return self._req("POST", f"{self.endpoint}/task_post", json=tasks)["tasks"]

    def tasks_ready(self) -> list[dict]:
        # Limit: 20 calls/minute. Keep at least 3.5 s between calls.
        wait = 3.5 - (time.time() - self._last_ready)
        if wait > 0:
            time.sleep(wait)
        self._last_ready = time.time()
        out = []
        for t in self._req("GET", f"{self.endpoint}/tasks_ready")["tasks"] or []:
            out.extend(t.get("result") or [])
        return out

    # --- live: one task per call, answer in the response (up to ~120 s), $0.004 each ---
    def live(self, task: dict) -> dict:
        return self._req("POST", f"{self.endpoint}/live/advanced", json=[task], timeout=200)["tasks"][0]

    def task_get(self, task_id: str) -> dict:
        """Returns the task object; check its status_code (20000 done, 4060x pending, else failed)."""
        body = self._req("GET", f"{self.endpoint}/task_get/advanced/{task_id}")
        return body["tasks"][0]
