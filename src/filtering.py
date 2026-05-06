from __future__ import annotations

from datetime import datetime, time

from zoneinfo import ZoneInfo

from src.models import Post


def _normalize_text(value: str) -> str:
    return " ".join(value.lower().split())


def post_in_date_range(post: Post, start_date, end_date, timezone: str) -> bool:
    tz = ZoneInfo(timezone)
    start_dt = datetime.combine(start_date, time.min).replace(tzinfo=tz)
    end_dt = datetime.combine(end_date, time.max).replace(tzinfo=tz)

    created_at = post.created_at
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=tz)
    else:
        created_at = created_at.astimezone(tz)
    return start_dt <= created_at <= end_dt


def match_author(post: Post, authors: list[str], mode: str) -> bool:
    if not authors:
        return True
    candidates = {_normalize_text(a) for a in authors}
    if mode == "user_key":
        return _normalize_text(post.author_key) in candidates
    return _normalize_text(post.author_name) in candidates


def match_keywords(post: Post, keywords: list[str]) -> list[str]:
    if not keywords:
        return []

    haystack = _normalize_text(f"{post.title} {post.content}")
    matched = []
    for keyword in keywords:
        key = _normalize_text(keyword)
        if key and key in haystack:
            matched.append(keyword)
    return matched


def apply_post_filters(
    posts: list[Post],
    start_date,
    end_date,
    timezone: str,
    authors: list[str],
    author_match_mode: str,
    keywords: list[str],
) -> list[Post]:
    results: list[Post] = []
    for post in posts:
        if not post_in_date_range(post, start_date, end_date, timezone):
            continue
        if not match_author(post, authors, author_match_mode):
            continue
        matched = match_keywords(post, keywords)
        if keywords and not matched:
            continue
        post.matched_keywords = matched
        results.append(post)
    return results
