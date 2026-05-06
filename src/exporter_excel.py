from __future__ import annotations

from pathlib import Path

import pandas as pd

from src.models import Post


def export_to_excel(posts: list[Post], output_path: Path) -> dict[str, int]:
    output_path.parent.mkdir(parents=True, exist_ok=True)

    post_rows = []
    comment_rows = []
    attachment_rows = []

    for post in posts:
        post_rows.append(
            {
                "post_id": post.post_id,
                "created_at": post.created_at.isoformat(sep=" ", timespec="seconds"),
                "author": post.author_name,
                "title": post.title,
                "content": post.content,
                "post_url": post.post_url,
                "collect_status": post.collect_status,
                "matched_keywords": ", ".join(post.matched_keywords),
            }
        )

        for comment in post.comments:
            comment_rows.append(
                {
                    "post_id": post.post_id,
                    "comment_id": comment.comment_id,
                    "parent_comment_id": comment.parent_comment_id or "",
                    "author": comment.author,
                    "content": comment.content,
                    "created_at": comment.created_at.isoformat(sep=" ", timespec="seconds"),
                }
            )

        for attachment in post.attachments:
            attachment_rows.append(
                {
                    "post_id": post.post_id,
                    "attachment_type": attachment.attachment_type,
                    "source_url": attachment.source_url,
                    "local_path": attachment.local_path,
                    "download_status": attachment.download_status,
                }
            )

    with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
        pd.DataFrame(post_rows).to_excel(writer, sheet_name="posts", index=False)
        pd.DataFrame(comment_rows).to_excel(writer, sheet_name="comments", index=False)
        pd.DataFrame(attachment_rows).to_excel(writer, sheet_name="attachments", index=False)

    return {
        "posts": len(post_rows),
        "comments": len(comment_rows),
        "attachments": len(attachment_rows),
    }
