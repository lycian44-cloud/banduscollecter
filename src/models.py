from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


@dataclass
class Attachment:
    attachment_id: str
    attachment_type: str
    source_url: str
    local_path: str = ""
    download_status: str = "pending"


@dataclass
class Comment:
    comment_id: str
    post_id: str
    parent_comment_id: Optional[str]
    author: str
    content: str
    created_at: datetime


@dataclass
class Post:
    post_id: str
    band_id: str
    author_name: str
    author_key: str
    title: str
    content: str
    created_at: datetime
    post_url: str
    collect_status: str = "ok"
    attachments: list[Attachment] = field(default_factory=list)
    comments: list[Comment] = field(default_factory=list)
    matched_keywords: list[str] = field(default_factory=list)
