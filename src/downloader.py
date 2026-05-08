from __future__ import annotations

import json
import os
import logging
import re
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from src.models import Post

# CDN·밴드에서 직링크(Referer 없는 requests)를 걸러내는 경우가 많아 브라우저에 가깝게 맞춤
_DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36"
)


_FALLBACK_BAND_ORIGIN = "https://band.us"


def _absolute_attachment_url(url: str, base_url: str) -> str:
    """밴드 HTML/API에서 오는 상대 경로(/band/.../media/...)를 requests용 절대 URL로 만듦."""
    u = (url or "").strip()
    if not u:
        return ""
    if u.startswith("//"):
        return "https:" + u
    parsed = urlparse(u)
    if parsed.scheme in ("http", "https") and parsed.netloc:
        return u
    # BAND_BASE_URL이 비어 있으면 urljoin이 상대 경로만 돌려주어 requests가 실패함.
    b = (base_url or "").strip().rstrip("/") or _FALLBACK_BAND_ORIGIN.rstrip("/")
    joined = urljoin(b + "/", u)
    if urlparse(joined).scheme not in ("http", "https"):
        joined = urljoin(_FALLBACK_BAND_ORIGIN.rstrip("/") + "/", u)
    return joined


def _make_image_http_session() -> requests.Session:
    s = requests.Session()
    retry = Retry(
        total=3,
        connect=3,
        read=3,
        backoff_factor=0.4,
        status_forcelist=(429, 500, 502, 503, 504),
        respect_retry_after_header=True,
        allowed_methods=frozenset(["GET"]),
    )
    adapter = HTTPAdapter(max_retries=retry)
    s.mount("http://", adapter)
    s.mount("https://", adapter)
    return s


def _guess_extension(url: str) -> str:
    parsed = urlparse(url)
    filename = Path(parsed.path).name
    ext = Path(filename).suffix.lower()
    return ext if ext else ".jpg"


def _sanitize_filename_part(value: str, fallback: str = "unknown") -> str:
    cleaned = re.sub(r"[^\w가-힣-]+", "_", value.strip(), flags=re.UNICODE)
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    return cleaned[:40] if cleaned else fallback


def _post_image_name_parts(post) -> tuple[str, str, str, str]:
    """폴더명·파일명 공통: post_id, YYYYMMDD_HHMMSS, 작성자, 학교명."""
    if isinstance(post.created_at, datetime):
        stamp = post.created_at.strftime("%Y%m%d_%H%M%S")
    else:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    author = _sanitize_filename_part(post.author_name, fallback="author")
    school = _extract_school_name(post.content)
    pid = _sanitize_filename_part((post.post_id or "").strip(), fallback="unknown_post")
    return pid, stamp, author, school


def _build_filename(post, index: int, source_url: str) -> str:
    pid, stamp, author, school = _post_image_name_parts(post)
    ext = _guess_extension(source_url)
    return f"{pid}_{stamp}_{author}_{school}_{index:02d}{ext}"


def _build_post_dirname(post) -> str:
    pid, stamp, author, school = _post_image_name_parts(post)
    return f"{pid}_{stamp}_{author}_{school}"


def _extract_school_name(content: str) -> str:
    text = content or ""
    # first_korean_school_pattern: ~고/~중/~초/대학교 (including 여고/남고)
    match = re.search(r"([가-힣]{1,20}(?:여고|남고|고|중|초|대학교))", text)
    if not match:
        return "unknown_school"
    return _sanitize_filename_part(match.group(1), fallback="unknown_school")


def _load_playwright_cookie_list(session_state_path: Path | None) -> list[dict[str, str]]:
    if not session_state_path or not session_state_path.is_file():
        return []
    try:
        raw = json.loads(session_state_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return []
    out: list[dict[str, str]] = []
    for c in raw.get("cookies", []):
        if not isinstance(c, dict):
            continue
        name = c.get("name", "")
        if not name:
            continue
        out.append(
            {
                "name": name,
                "value": c.get("value", "") or "",
                "domain": (c.get("domain") or "").strip(),
                "path": (c.get("path") or "/").strip() or "/",
            }
        )
    return out


def _host_matches_cookie_domain(host: str, domain: str) -> bool:
    host = host.lower()
    d = domain.lstrip(".").lower()
    if not d:
        return True
    return host == d or host.endswith("." + d)


def _cookie_header_for_url(url: str, cookies: list[dict[str, str]]) -> str:
    """Playwright 쿠키를 URL 호스트에 맞게 `Cookie` 헤더 한 줄로 합침 (도메인 불일치 제외)."""
    try:
        host = (urlparse(url).hostname or "").lower()
    except ValueError:
        host = ""
    if not host:
        return ""
    parts: list[str] = []
    for c in cookies:
        dom = c.get("domain", "")
        if dom and not _host_matches_cookie_domain(host, dom):
            continue
        name, value = c.get("name", ""), c.get("value", "")
        if name:
            parts.append(f"{name}={value}")
    return "; ".join(parts)


def _sec_fetch_site(referer: str, image_url: str) -> str:
    try:
        img_h = (urlparse(image_url).hostname or "").lower()
        ref_h = (urlparse(referer).hostname or "").lower()
    except ValueError:
        return "cross-site"
    if img_h and ref_h and img_h == ref_h:
        return "same-origin"
    return "cross-site"


def _build_image_headers(referer: str, image_url: str) -> dict[str, str]:
    return {
        "User-Agent": _DEFAULT_UA,
        "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
        "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
        "Referer": referer,
        "Sec-Fetch-Dest": "image",
        "Sec-Fetch-Mode": "no-cors",
        "Sec-Fetch-Site": _sec_fetch_site(referer, image_url),
    }


def _referer_for_post(post: Post, base_url: str) -> str:
    u = (post.post_url or "").strip()
    if u.startswith("http"):
        return u
    if u:
        abs_ref = _absolute_attachment_url(u, base_url)
        if abs_ref and urlparse(abs_ref).scheme in ("http", "https"):
            return abs_ref
    b = (base_url or "").strip().rstrip("/") or _FALLBACK_BAND_ORIGIN.rstrip("/")
    pid = (post.post_id or "").strip()
    if pid:
        return f"{b}/band/{post.band_id}/post/{pid}"
    return f"{b}/band/{post.band_id}/post"


def _looks_like_html_body(content: bytes, content_type: str) -> bool:
    if "text/html" in (content_type or "").lower():
        return True
    if len(content) < 5000 and (b"<html" in content[:500].lower() or b"<!doctype" in content[:200].lower()):
        return True
    return False


def _start_playwright_request_context(
    session_state_path: Path,
    log: logging.Logger,
):
    """Band가 requests GET에 HTML만 줄 때, 저장 세션으로 브라우저와 동일하게 쿠키를 실어 재요청."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        log.warning("image download: Playwright 미설치 — pip install playwright 후 playwright install")
        return None, None
    try:
        pw = sync_playwright().start()
        api = pw.request.new_context(
            storage_state=str(session_state_path.resolve()),
            user_agent=_DEFAULT_UA,
        )
        log.info("image download: Playwright API 폴백 활성 (requests가 HTML을 줄 때 자동 재시도)")
        return pw, api
    except Exception as exc:  # noqa: BLE001
        log.warning("image download: Playwright API 컨텍스트 생성 실패 — %s", exc)
        return None, None


def _playwright_get_image(
    api,
    url: str,
    referer: str,
    timeout_sec: int,
) -> tuple[bytes | None, str]:
    """(body, content_type) — 실패 시 (None, '')."""
    try:
        ms = max(5_000, int(timeout_sec * 1000))
        r = api.get(
            url,
            headers={
                "Referer": referer,
                "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
                "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
            },
            timeout=ms,
        )
    except Exception:  # noqa: BLE001
        return None, ""
    if not r.ok:
        return None, (r.headers.get("content-type") or "") if r.headers else ""
    try:
        body = r.body()
    except Exception:  # noqa: BLE001
        return None, ""
    ct = (r.headers.get("content-type") or "") if r.headers else ""
    return body, ct


def download_post_images(
    posts: list[Post],
    image_root: Path,
    timeout: int = 20,
    *,
    session_state_path: Path | None = None,
    base_url: str = "https://band.us",
    logger: logging.Logger | None = None,
    playwright_context_request=None,
) -> None:
    log = logger or logging.getLogger(__name__)
    cookie_list = _load_playwright_cookie_list(session_state_path)
    log.info(
        "image download diag: cwd=%s image_root=%s session_state=%s session_exists=%s cookie_entries=%s playwright_ctx=%s",
        os.getcwd(),
        str(image_root.resolve()),
        str(session_state_path.resolve()) if session_state_path else "",
        bool(session_state_path and session_state_path.is_file()),
        len(cookie_list),
        playwright_context_request is not None,
    )
    if session_state_path and session_state_path.is_file():
        log.info("image download: loaded %s cookies from %s", len(cookie_list), session_state_path)
    elif session_state_path:
        log.info("image download: no session file at %s (Referer+UA only)", session_state_path)

    http_session = _make_image_http_session()
    pw = None
    pw_api = None
    if playwright_context_request is not None:
        log.info("image download: 수집 브라우저 컨텍스트.request 사용 (미디어 HTML 방지)")
    elif session_state_path and session_state_path.is_file():
        pw, pw_api = _start_playwright_request_context(session_state_path, log)

    image_root.mkdir(parents=True, exist_ok=True)
    try:
        _download_post_images_inner(
            posts,
            image_root,
            timeout,
            base_url,
            log,
            http_session,
            cookie_list,
            playwright_context_request,
            pw_api,
        )
    finally:
        if pw_api is not None:
            try:
                pw_api.dispose()
            except Exception:  # noqa: BLE001
                pass
        if pw is not None:
            try:
                pw.stop()
            except Exception:  # noqa: BLE001
                pass


def _download_post_images_inner(
    posts: list[Post],
    image_root: Path,
    timeout: int,
    base_url: str,
    log: logging.Logger,
    http_session: requests.Session,
    cookie_list: list[dict[str, str]],
    context_request,
    pw_api,
) -> None:
    for post in posts:
        image_attachments = [
            attachment
            for attachment in post.attachments
            if attachment.attachment_type == "image" and bool((attachment.source_url or "").strip())
        ]
        if not image_attachments:
            continue

        base_dirname = _build_post_dirname(post)
        post_dir = image_root / base_dirname
        post_dir.mkdir(parents=True, exist_ok=True)

        referer = _referer_for_post(post, base_url)

        for idx, attachment in enumerate(image_attachments, start=1):
            url = _absolute_attachment_url(attachment.source_url, base_url)
            if not url:
                continue
            attachment.source_url = url
            filename = _build_filename(post, idx, url)
            path = post_dir / filename
            if path.is_file() and path.stat().st_size > 0:
                attachment.local_path = str(path.resolve())
                attachment.download_status = "skipped"
                log.debug("image download skip (already exists): post=%s path=%s", post.post_id, path.name)
                continue

            cookie_h = _cookie_header_for_url(url, cookie_list)
            headers = dict(_build_image_headers(referer, url))
            if cookie_h:
                headers["Cookie"] = cookie_h

            saved = False
            req_err: str | None = None
            http_code: str | None = None
            http_ct: str | None = None
            try:
                response = http_session.get(url, headers=headers, timeout=timeout)
                response.raise_for_status()
                data = response.content
                ct = response.headers.get("Content-Type", "")
                if data and not _looks_like_html_body(data, ct) and len(data) > 0:
                    try:
                        path.write_bytes(data)
                    except OSError as wexc:
                        req_err = str(wexc)
                    else:
                        attachment.local_path = str(path)
                        attachment.download_status = "downloaded"
                        saved = True
                elif _looks_like_html_body(data, ct):
                    log.warning(
                        "image download: requests가 HTML post=%s url=%s Content-Type=%s — Playwright API로 재시도",
                        post.post_id,
                        url[:120],
                        ct or "?",
                    )
                elif len(data) == 0:
                    req_err = "empty body"
            except requests.HTTPError as exc:
                resp = exc.response
                http_code = str(resp.status_code) if resp is not None else "?"
                http_ct = (resp.headers.get("Content-Type", "") if resp is not None else "") or "?"
                req_err = f"HTTP {http_code}"
            except (requests.RequestException, OSError) as exc:
                req_err = str(exc)

            for api, label in (
                (context_request, "브라우저 컨텍스트"),
                (pw_api, "storage_state"),
            ):
                if saved or api is None:
                    continue
                data2, ct2 = _playwright_get_image(api, url, referer, timeout)
                if data2 and not _looks_like_html_body(data2, ct2) and len(data2) > 0:
                    try:
                        path.write_bytes(data2)
                    except OSError as wexc:
                        req_err = str(wexc)
                    else:
                        attachment.local_path = str(path)
                        attachment.download_status = "downloaded"
                        log.info("image download: post=%s 저장됨 (Playwright %s)", post.post_id, label)
                        saved = True
                        break
                if data2 and _looks_like_html_body(data2, ct2):
                    log.warning(
                        "image download: Playwright(%s) HTML post=%s url=%s Content-Type=%s",
                        label,
                        post.post_id,
                        url[:120],
                        ct2 or "?",
                    )

            if not saved:
                attachment.local_path = ""
                attachment.download_status = "failed"
                if http_code is not None:
                    log.warning(
                        "image download failed HTTP %s: post=%s url=%s Content-Type=%s",
                        http_code,
                        post.post_id,
                        url[:120],
                        http_ct or "?",
                    )
                elif req_err:
                    log.warning(
                        "image download failed: post=%s url=%s — %s",
                        post.post_id,
                        url[:120],
                        req_err,
                    )
                else:
                    log.warning(
                        "image download failed: post=%s url=%s — HTML 또는 빈 응답 (requests·Playwright)",
                        post.post_id,
                        url[:120],
                    )
