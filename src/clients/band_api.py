from __future__ import annotations

import time
from datetime import datetime

import requests

from src.models import Attachment, Comment, Post


class BandAPIClient:
    BASE_API = "https://openapi.band.us/v2"

    def __init__(
        self,
        access_token: str,
        timeout: int = 15,
        retry_count: int = 3,
        backoff_seconds: float = 1.0,
        request_delay_seconds: float = 0.0,
    ) -> None:
        self.access_token = access_token
        self.timeout = timeout
        self.retry_count = max(1, retry_count)
        self.backoff_seconds = max(0.0, backoff_seconds)
        self.request_delay_seconds = max(0.0, request_delay_seconds)

    def available(self) -> bool:
        return bool(self.access_token)

    def fetch_posts(self, band_id: str) -> list[Post]:
        if not self.available():
            return []

        params = {"access_token": self.access_token, "band_key": band_id}
        url = f"{self.BASE_API}/band/posts"
        payload = self._get_json_with_retry(url, params)

        items = payload.get("result_data", {}).get("items", [])
        return [self._parse_post(item, band_id) for item in items]

    def _get_json_with_retry(self, url: str, params: dict) -> dict:
        last_error = None
        for attempt in range(1, self.retry_count + 1):
            try:
                response = requests.get(url, params=params, timeout=self.timeout)
                response.raise_for_status()
                if self.request_delay_seconds:
                    time.sleep(self.request_delay_seconds)
                return response.json()
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                if attempt < self.retry_count:
                    wait_sec = self.backoff_seconds * attempt
                    if wait_sec:
                        time.sleep(wait_sec)
                else:
                    raise last_error
        raise RuntimeError("request retry logic reached unexpected state")

    def _parse_post(self, item: dict, band_id: str) -> Post:
        post_id = str(item.get("post_key", ""))
        author = item.get("author", {}) or {}
        title = item.get("title", "") or ""
        content = item.get("content", "") or ""
        created_at = self._parse_timestamp(item.get("created_at"))
        post_url = item.get("url", "") or ""

        attachments = []
        photos = item.get("photos", []) or []
        for idx, photo in enumerate(photos, start=1):
            attachments.append(
                Attachment(
                    attachment_id=f"{post_id}_{idx}",
                    attachment_type="image",
                    source_url=photo.get("url", "") or "",
                )
            )

        comments = []
        for c in item.get("comments", []) or []:
            comments.append(
                Comment(
                    comment_id=str(c.get("comment_key", "")),
                    post_id=post_id,
                    parent_comment_id=str(c.get("parent_comment_key", "")) or None,
                    author=(c.get("author", {}) or {}).get("name", ""),
                    content=c.get("content", "") or "",
                    created_at=self._parse_timestamp(c.get("created_at")),
                )
            )

        return Post(
            post_id=post_id,
            band_id=band_id,
            author_name=author.get("name", "") or "",
            author_key=str(author.get("user_key", "") or ""),
            title=title,
            content=content,
            created_at=created_at,
            post_url=post_url,
            attachments=attachments,
            comments=comments,
        )

    @staticmethod
    def _parse_timestamp(value) -> datetime:
        if isinstance(value, (int, float)):
            return datetime.fromtimestamp(value)
        if isinstance(value, str):
            for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
                try:
                    return datetime.strptime(value, fmt)
                except ValueError:
                    continue
        return datetime.now()
