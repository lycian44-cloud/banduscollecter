"""Telegram Bot API 알림 (수집 마일스톤·선택 로그 스트림)."""

from __future__ import annotations

import logging
import os
import time
from typing import Any

import requests

MAX_MESSAGE_LEN = 4096
TG_API = "https://api.telegram.org/bot{token}/sendMessage"
VERBOSE_THROTTLE_SEC = 12.0


def _notify_mode() -> str:
    return (os.getenv("TELEGRAM_NOTIFY") or "milestones").strip().lower()


def telegram_credentials_configured() -> bool:
    return bool((os.getenv("TELEGRAM_BOT_TOKEN") or "").strip() and (os.getenv("TELEGRAM_CHAT_ID") or "").strip())


def milestones_enabled() -> bool:
    if not telegram_credentials_configured():
        return False
    m = _notify_mode()
    if m in ("off", "false", "0", "no"):
        return False
    return m in ("milestones", "verbose", "1", "true", "yes", "on")


def verbose_log_to_telegram_enabled() -> bool:
    return telegram_credentials_configured() and _notify_mode() == "verbose"


def send_telegram_with_credentials(token: str, chat_id: str, text: str, *, timeout: float = 20.0) -> bool:
    """테스트 발송 등 일회성 호출(환경변수 무관)."""
    token = token.strip()
    chat_id = chat_id.strip()
    if not token or not chat_id:
        return False
    body = text if len(text) <= MAX_MESSAGE_LEN else text[: MAX_MESSAGE_LEN - 24] + "\n…(truncated)"
    url = TG_API.format(token=token)
    try:
        r = requests.post(
            url,
            json={"chat_id": chat_id, "text": body},
            timeout=timeout,
        )
        return bool(r.ok)
    except (requests.RequestException, OSError):
        return False


def send_telegram_text(text: str, *, timeout: float = 20.0) -> bool:
    """Bot API sendMessage. 자격 증명 없으면 False."""
    token = (os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
    chat_id = (os.getenv("TELEGRAM_CHAT_ID") or "").strip()
    if not token or not chat_id:
        return False
    body = text if len(text) <= MAX_MESSAGE_LEN else text[: MAX_MESSAGE_LEN - 24] + "\n…(truncated)"
    url = TG_API.format(token=token)
    try:
        r = requests.post(
            url,
            json={"chat_id": chat_id, "text": body},
            timeout=timeout,
        )
        return bool(r.ok)
    except (requests.RequestException, OSError):
        return False


def notify_milestone(text: str) -> None:
    if not milestones_enabled():
        return
    send_telegram_text(text)


def notify_failure(text: str) -> None:
    """실패 알림: milestones/verbose 시 전송, off 가 아니고 자격 증명 있을 때."""
    if not telegram_credentials_configured():
        return
    m = _notify_mode()
    if m in ("off", "false", "0", "no"):
        return
    send_telegram_text(text)


class TelegramVerboseLogHandler(logging.Handler):
    """TELEGRAM_NOTIFY=verbose 일 때 INFO 이상을 스로틀하여 전송."""

    def __init__(self) -> None:
        super().__init__(level=logging.INFO)
        self._last_emit = 0.0

    def emit(self, record: logging.LogRecord) -> None:
        if not verbose_log_to_telegram_enabled():
            return
        try:
            msg = self.format(record)
            now = time.monotonic()
            if record.levelno < logging.ERROR:
                if now - self._last_emit < VERBOSE_THROTTLE_SEC:
                    return
                self._last_emit = now
            send_telegram_text(msg)
        except Exception:  # noqa: BLE001
            pass


def build_run_summary(
    *,
    band_id: str,
    start_date: Any,
    end_date: Any,
    phase: str,
    extra: str = "",
) -> str:
    line = f"[Band 수집] {phase}\n밴드 {band_id} · 기간 {start_date} ~ {end_date}"
    if extra:
        line += f"\n{extra}"
    return line
