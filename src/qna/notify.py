from __future__ import annotations

import os
import smtplib
from email.message import EmailMessage
from typing import Any

ADMIN_EMAIL = "lycian44@gmail.com"


def notify_recipient() -> str:
    return (os.getenv("QNA_NOTIFY_EMAIL") or ADMIN_EMAIL).strip() or ADMIN_EMAIL


def _smtp_settings() -> dict[str, str] | None:
    host = (os.getenv("QNA_SMTP_HOST") or "").strip()
    user = (os.getenv("QNA_SMTP_USER") or "").strip()
    password = (os.getenv("QNA_SMTP_PASSWORD") or "").strip()
    if not host or not user or not password:
        return None
    port = (os.getenv("QNA_SMTP_PORT") or "587").strip() or "587"
    sender = (os.getenv("QNA_SMTP_FROM") or user).strip() or user
    return {"host": host, "port": port, "user": user, "password": password, "sender": sender}


def build_new_post_message(post: dict[str, Any]) -> EmailMessage:
    visibility = "비공개" if post.get("private") else "공개"
    subject = f"[BandusCollector 게시판] {post.get('title') or '새 게시글'}"
    body = "\n".join(
        [
            "게시판에 새 글이 등록되었습니다.",
            "",
            f"작성자: {post.get('name') or ''}",
            f"공개 여부: {visibility}",
            f"제목: {post.get('title') or ''}",
            "",
            str(post.get("body") or ""),
        ]
    )
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = (_smtp_settings() or {}).get("sender") or notify_recipient()
    message["To"] = notify_recipient()
    message.set_content(body)
    return message


def send_new_post_email(post: dict[str, Any]) -> bool:
    """Send the new post to the admin mailbox from the mailer job. Missing SMTP settings returns False."""
    settings = _smtp_settings()
    if settings is None:
        return False
    message = build_new_post_message(post)
    message.replace_header("From", settings["sender"])
    try:
        with smtplib.SMTP(settings["host"], int(settings["port"]), timeout=12) as smtp:
            smtp.ehlo()
            smtp.starttls()
            smtp.ehlo()
            smtp.login(settings["user"], settings["password"])
            smtp.send_message(message)
        return True
    except (OSError, smtplib.SMTPException, ValueError):
        return False
