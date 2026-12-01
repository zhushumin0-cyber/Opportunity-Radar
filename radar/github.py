from __future__ import annotations

import json
import os
import ssl
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any

from .config import GitHubConfig


class GitHubAPIError(RuntimeError):
    pass


@dataclass
class RateLimit:
    remaining: int | None = None
    reset_epoch: int | None = None


class GitHubClient:
    base_url = "https://api.github.com"

    def __init__(self, config: GitHubConfig):
        self.config = config
        self.token = os.getenv(config.token_env)
        self.rate_limit = RateLimit()
        self.ssl_context = _trusted_ssl_context()
        self.use_windows_curl = False

    def _get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        query = urllib.parse.urlencode(params or {})
        url = f"{self.base_url}{path}" + (f"?{query}" if query else "")
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "opportunity-radar-mvp/0.1",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        if self.use_windows_curl:
            return self._get_with_windows_curl(url, headers)
        request = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(
                request,
                timeout=self.config.request_timeout_seconds,
                context=self.ssl_context,
            ) as response:
                self.rate_limit.remaining = _as_int(response.headers.get("X-RateLimit-Remaining"))
                self.rate_limit.reset_epoch = _as_int(response.headers.get("X-RateLimit-Reset"))
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            if exc.code in (403, 429):
                reset = exc.headers.get("X-RateLimit-Reset")
                hint = f" Rate limit resets at epoch {reset}." if reset else ""
                raise GitHubAPIError(f"GitHub API rate limited ({exc.code}).{hint}") from exc
            raise GitHubAPIError(f"GitHub API returned {exc.code}: {body[:300]}") from exc
        except urllib.error.URLError as exc:
            if os.name == "nt" and "CERTIFICATE_VERIFY_FAILED" in str(exc.reason):
                self.use_windows_curl = True
                return self._get_with_windows_curl(url, headers)
            raise GitHubAPIError(f"Cannot reach GitHub API: {exc.reason}") from exc

    def _get_with_windows_curl(self, url: str, headers: dict[str, str]) -> dict[str, Any]:
        """Fallback to Windows Schannel without placing authorization in process arguments."""
        marker = "\n__RADAR_CURL_META__"
        config_input = "\n".join(
            f"header = {json.dumps(f'{name}: {value}')}" for name, value in headers.items()
        ) + "\n"
        command = [
            "curl.exe",
            "--silent",
            "--show-error",
            "--location",
            "--max-time",
            str(self.config.request_timeout_seconds),
            "--config",
            "-",
            "--write-out",
            marker + "%{http_code}|%header{x-ratelimit-remaining}|%header{x-ratelimit-reset}",
            url,
        ]
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            result = subprocess.run(
                command,
                input=config_input,
                text=True,
                encoding="utf-8",
                errors="replace",
                capture_output=True,
                timeout=self.config.request_timeout_seconds + 5,
                creationflags=creation_flags,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise GitHubAPIError(f"Cannot reach GitHub API through Windows networking: {exc}") from exc
        if marker not in result.stdout:
            detail = result.stderr.strip() or "no response metadata"
            raise GitHubAPIError(f"GitHub request failed through Windows networking: {detail}")
        body, metadata = result.stdout.rsplit(marker, 1)
        status_text, remaining_text, reset_text = (metadata.split("|", 2) + ["", ""])[:3]
        status = _as_int(status_text) or 0
        self.rate_limit.remaining = _as_int(remaining_text)
        self.rate_limit.reset_epoch = _as_int(reset_text)
        if status in (403, 429):
            hint = f" Rate limit resets at epoch {reset_text}." if reset_text else ""
            raise GitHubAPIError(f"GitHub API rate limited ({status}).{hint}")
        if status >= 400 or status == 0:
            raise GitHubAPIError(f"GitHub API returned {status}: {body[:300]}")
        try:
            return json.loads(body)
        except json.JSONDecodeError as exc:
            raise GitHubAPIError("GitHub returned a non-JSON response") from exc

    def search_repositories(self, query: str, limit: int) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        per_page = min(100, max(1, limit))
        page = 1
        while len(results) < limit:
            payload = self._get(
                "/search/repositories",
                {"q": query, "sort": "stars", "order": "desc", "per_page": per_page, "page": page},
            )
            items = payload.get("items", [])
            results.extend(items)
            if len(items) < per_page:
                break
            page += 1
            time.sleep(0.15)
        return results[:limit]

    def get_repository(self, full_name: str) -> dict[str, Any]:
        safe_name = urllib.parse.quote(full_name, safe="/")
        return self._get(f"/repos/{safe_name}")


def _as_int(value: str | None) -> int | None:
    try:
        return int(value) if value is not None else None
    except ValueError:
        return None


def _trusted_ssl_context() -> ssl.SSLContext:
    """Use OpenSSL defaults plus the Windows user/machine trusted root stores."""
    context = ssl.create_default_context()
    enum_certificates = getattr(ssl, "enum_certificates", None)
    if enum_certificates is None:
        return context
    for store_name in ("ROOT", "CA"):
        try:
            certificates = enum_certificates(store_name)
        except OSError:
            continue
        for certificate, encoding, _trust in certificates:
            if encoding != "x509_asn":
                continue
            try:
                context.load_verify_locations(cadata=ssl.DER_cert_to_PEM_cert(certificate))
            except ssl.SSLError:
                continue
    return context

