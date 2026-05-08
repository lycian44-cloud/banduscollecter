"""프로젝트 루트 `.env` 키 병합(원자적 갱신)."""

from __future__ import annotations

import re
from pathlib import Path


def default_dotenv_path() -> Path:
    """기본 `.env` 경로.

    - `BANDUS_PROJECT_ROOT`가 있으면 그 아래 `.env`를 우선 사용 (배포/패키징 런타임)
    - 없으면 `src/env_merge.py` 기준 리포지토리 루트의 `.env`
    """
    import os

    root = (os.getenv("BANDUS_PROJECT_ROOT") or "").strip()
    if root:
        try:
            return (Path(root).expanduser().resolve() / ".env").resolve()
        except OSError:
            pass
    return Path(__file__).resolve().parent.parent / ".env"


def quote_env_value(val: str) -> str:
    if not val:
        return '""'
    if re.search(r'[\s\n"#=]', val):
        esc = val.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{esc}"'
    return val


def merge_env_file(env_path: Path, updates: dict[str, str]) -> None:
    """기존 파일 유지하며 키만 덮어쓰기·없으면 파일 끝에 추가. 임시 파일 후 replace."""
    env_path.parent.mkdir(parents=True, exist_ok=True)
    assigned: set[str] = set()
    out_lines: list[str] = []

    if env_path.is_file():
        raw = env_path.read_text(encoding="utf-8")
        for line in raw.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                out_lines.append(line)
                continue
            if "=" not in line:
                out_lines.append(line)
                continue
            key = line.split("=", 1)[0].strip()
            if key in updates:
                out_lines.append(f"{key}={quote_env_value(updates[key])}")
                assigned.add(key)
            else:
                out_lines.append(line)
        # 파일 끝에 줄바꿈 없으면 마지막 줄과 합쳐질 수 있음 — splitlines 처리됨
    else:
        raw = ""

    for key, val in updates.items():
        if key not in assigned:
            out_lines.append(f"{key}={quote_env_value(val)}")

    text = "\n".join(out_lines)
    if text and not text.endswith("\n"):
        text += "\n"

    tmp = env_path.with_suffix(env_path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(env_path)


def apply_updates_to_environ(updates: dict[str, str]) -> None:
    import os

    for k, v in updates.items():
        os.environ[str(k)] = str(v)
