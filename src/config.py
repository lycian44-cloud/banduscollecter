from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from dotenv import load_dotenv
from zoneinfo import ZoneInfo


def _parse_csv(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


def _merge_environ(overrides: Mapping[str, str] | None) -> dict[str, str]:
    merged: dict[str, str] = {}
    for k, v in os.environ.items():
        merged[k] = v if isinstance(v, str) else str(v)
    if overrides:
        for k, v in overrides.items():
            merged[str(k)] = str(v)
    return merged


def _lookup(merged: dict[str, str], key: str, default: str = "") -> str:
    if key not in merged:
        return default
    v = merged[key]
    return v.strip() if isinstance(v, str) else str(v)


def _project_root(merged: dict[str, str]) -> Path:
    """웹(uvicorn) cwd와 무관하게 output·세션 경로를 통일하기 위한 리포지토리 루트."""
    raw = _lookup(merged, "BANDUS_PROJECT_ROOT", "").strip()
    if raw:
        return Path(raw).expanduser().resolve()
    # src/config.py -> parent "src" -> parent 프로젝트 루트
    return Path(__file__).resolve().parent.parent


def _resolve_path_relative_to_project(path: Path, root: Path) -> Path:
    if path.is_absolute():
        return path.resolve()
    return (root / path).resolve()


@dataclass
class AppConfig:
    band_id: str
    start_date: date
    end_date: date
    end_date_latest: bool
    keywords: list[str]
    authors: list[str]
    author_match_mode: str
    output_dir: Path
    timezone: str
    access_token: str
    email: str
    password: str
    login_url: str
    base_url: str
    browser: str
    browser_headless: bool
    session_state_path: Path
    request_retry_count: int
    request_backoff_seconds: float
    request_delay_seconds: float
    debug_dump_on_failure: bool
    debug_dump_dir: Path
    post_selectors: list[str]
    title_selectors: list[str]
    content_selectors: list[str]
    author_selectors: list[str]
    datetime_selectors: list[str]
    comment_selectors: list[str]
    browser_collect_mode: str
    modal_selectors: list[str]
    modal_close_selectors: list[str]
    post_click_selectors: list[str]
    modal_max_posts: int
    collect_until_range: bool
    feed_collect_max_urls: int
    max_recent_posts: int
    auto_limits: bool
    avg_posts_per_day: int
    feed_collect_max_rounds: int
    feed_collect_time_budget_seconds: float
    hybrid_failure_threshold: float
    manual_assist_seconds: int
    session_mode: str
    default_run_mode: str
    post_id_decrement_collect: bool
    post_id_decrement_max_attempts: int
    post_id_decrement_consecutive_fail: int
    post_id_decrement_time_budget_seconds: int

    @property
    def image_dir(self) -> Path:
        return self.output_dir / "images"


def get_config_warnings(config: AppConfig) -> list[str]:
    warnings: list[str] = []
    has_saved_session = bool(config.session_state_path and config.session_state_path.exists())
    has_email_password = bool(config.email and config.password)
    if not config.access_token and not has_saved_session and not has_email_password:
        warnings.append(
            "BAND_ACCESS_TOKEN 또는 저장된 세션(BAND_SESSION_STATE_PATH) 또는 BAND_EMAIL/BAND_PASSWORD 중 하나는 필요합니다. "
            "배포 환경에서는 '수동 로그인 → 세션 저장' 경로를 권장합니다."
        )
    if config.band_id in {"test-band", "your_band_id"}:
        warnings.append("BAND_ID가 플레이스홀더입니다. 실제 밴드 ID(예: 68854565)로 바꿔주세요.")
    if config.email and "@" not in config.email and not config.session_state_path.exists():
        warnings.append("BAND_EMAIL 형식이 이메일 주소가 아닐 수 있습니다. example@domain.com 형태를 권장합니다.")
    if not config.keywords:
        warnings.append("KEYWORDS가 비어 있어 작성자 기준만으로 수집됩니다.")
    if not config.authors:
        warnings.append("AUTHORS가 비어 있어 키워드 기준만으로 수집됩니다.")
    if config.request_retry_count < 1:
        warnings.append("REQUEST_RETRY_COUNT는 1 이상을 권장합니다.")
    if config.browser_collect_mode not in {"list", "modal", "hybrid", "manual"}:
        warnings.append("BROWSER_COLLECT_MODE는 list/modal/hybrid/manual 중 하나여야 합니다.")
    if config.session_mode not in {"keep_playwright_open", "close_after_run"}:
        warnings.append("SESSION_MODE는 keep_playwright_open/close_after_run 중 하나여야 합니다.")
    if config.default_run_mode not in {"safe_manual", "auto_try_first", "strict_attach"}:
        warnings.append("DEFAULT_RUN_MODE는 safe_manual/auto_try_first/strict_attach 중 하나여야 합니다.")
    if config.collect_until_range and config.feed_collect_max_urls < 500:
        warnings.append(
            "COLLECT_UNTIL_RANGE 모드에서 FEED_COLLECT_MAX_URLS(최근 게시글 목표치)가 매우 작습니다. 기간 내 글이 목표치에 못 미쳐 누락될 수 있습니다."
        )
    if config.max_recent_posts and config.max_recent_posts < 20:
        warnings.append("MAX_RECENT_POSTS가 매우 작습니다. 기간 내 글이 상한에 잘릴 수 있습니다.")
    return warnings


def load_config(overrides: Mapping[str, str] | None = None) -> AppConfig:
    # Prefer an explicit project root (used by packaged builds).
    _root_from_env = (os.getenv("BANDUS_PROJECT_ROOT") or "").strip()
    if _root_from_env:
        try:
            load_dotenv(Path(_root_from_env).expanduser().resolve() / ".env", override=False)
        except OSError:
            pass

    _repo_root_default = Path(__file__).resolve().parent.parent
    load_dotenv(_repo_root_default / ".env", override=False)
    load_dotenv()
    merged = _merge_environ(overrides)
    project_root = _project_root(merged)
    e = lambda k, d="": _lookup(merged, k, d)

    band_id = e("BAND_ID", "")
    start_date = e("START_DATE", "")
    end_date = e("END_DATE", "")
    end_date_latest = e("END_DATE_LATEST", "false").lower() in {"1", "true", "yes", "y", "on"}
    keywords = _parse_csv(e("KEYWORDS", ""))
    authors = _parse_csv(e("AUTHORS", ""))
    author_match_mode = e("AUTHOR_MATCH_MODE", "display_name")
    output_dir = _resolve_path_relative_to_project(Path(e("OUTPUT_DIR", "output")), project_root)
    timezone = e("TIMEZONE", "Asia/Seoul")
    browser_headless = e("BAND_BROWSER_HEADLESS", "true").lower() in {"1", "true", "yes", "y"}
    session_state_path = _resolve_path_relative_to_project(
        Path(e("BAND_SESSION_STATE_PATH", "output/session_state.json")),
        project_root,
    )
    request_retry_count = int(e("REQUEST_RETRY_COUNT", "3"))
    request_backoff_seconds = float(e("REQUEST_BACKOFF_SECONDS", "1.0"))
    request_delay_seconds = float(e("REQUEST_DELAY_SECONDS", "0.7"))
    debug_dump_on_failure = e("DEBUG_DUMP_ON_FAILURE", "true").lower() in {"1", "true", "yes", "y"}
    debug_dump_dir = _resolve_path_relative_to_project(Path(e("DEBUG_DUMP_DIR", "output/debug")), project_root)
    post_selectors = _parse_csv(
        e(
            "POST_SELECTORS",
            "article._postMainWrap,article.cContentsCard._postMainWrap,[data-viewname='DPostListItemView'],article",
        )
    )
    title_selectors = _parse_csv(e("TITLE_SELECTORS", ".postTitle,.title,[class*='title']"))
    content_selectors = _parse_csv(e("CONTENT_SELECTORS", ".txtBody,.postText,.txt,.content,[class*='text']"))
    author_selectors = _parse_csv(e("AUTHOR_SELECTORS", ".postWriterInfoWrap .text,.author,.name,[class*='author']"))
    datetime_selectors = _parse_csv(
        e("DATETIME_SELECTORS", ".postWriterInfoWrap time,time.time,time[title*='년'],time,[class*='time'] time")
    )
    comment_selectors = _parse_csv(
        e(
            "COMMENT_SELECTORS",
            "[data-viewname='DCommentListCollectionView'] [data-comment-key],[data-viewname*='Comment'] [data-comment-key],.sCommentList [data-comment-key],.sCommentList li,.commentList li,.uCommentList li",
        )
    )
    browser_collect_mode = e("BROWSER_COLLECT_MODE", "hybrid").lower()
    modal_selectors = _parse_csv(
        e("MODAL_SELECTORS", ".uDialog,.lyContents,[data-viewname='DPostView'],.cLayerContents,.modal")
    )
    modal_close_selectors = _parse_csv(
        e("MODAL_CLOSE_SELECTORS", "button[aria-label='닫기'],.uDialog button.close,.btnClose,.uButtonClose")
    )
    post_click_selectors = _parse_csv(
        e("POST_CLICK_SELECTORS", "a[href*='/post/'],.postBody,.postMain,.cContentsCard")
    )
    modal_max_posts = int(e("MODAL_MAX_POSTS", "20"))
    collect_until_range = e("COLLECT_UNTIL_RANGE", "false").lower() in {"1", "true", "yes", "y"}
    feed_collect_max_urls = int(e("FEED_COLLECT_MAX_URLS", "50000"))
    max_recent_posts = int(e("MAX_RECENT_POSTS", "120"))
    auto_limits = e("AUTO_LIMITS", "true").lower() in {"1", "true", "yes", "y", "on"}
    avg_posts_per_day = int(e("AVG_POSTS_PER_DAY", "20"))
    auto_min = int(e("AUTO_LIMITS_MIN", "40"))
    auto_max = int(e("AUTO_LIMITS_MAX", "2000"))
    buffer_ratio = float(e("AUTO_LIMITS_BUFFER_RATIO", "0.30"))
    buffer_min = int(e("AUTO_LIMITS_BUFFER_MIN", "50"))
    feed_collect_max_rounds = int(e("FEED_COLLECT_MAX_ROUNDS", "500"))
    feed_collect_time_budget_seconds = float(e("FEED_COLLECT_TIME_BUDGET_SECONDS", "3600"))
    hybrid_failure_threshold = float(e("HYBRID_FAILURE_THRESHOLD", "0.35"))
    manual_assist_seconds = int(e("MANUAL_ASSIST_SECONDS", "35"))
    session_mode = e("SESSION_MODE", "keep_playwright_open").lower()
    default_run_mode = e("DEFAULT_RUN_MODE", "safe_manual").lower()
    post_id_decrement_collect = e("POST_ID_DECREMENT_COLLECT", "false").lower() in {"1", "true", "yes", "y", "on"}
    # Defaults for decrement-collect: make them range-aware unless user explicitly overrides via env.
    post_id_decrement_consecutive_fail = int(e("POST_ID_DECREMENT_CONSECUTIVE_FAIL", "30"))
    raw_decrement_max_attempts = _lookup(merged, "POST_ID_DECREMENT_MAX_ATTEMPTS", "").strip()
    raw_decrement_time_budget = _lookup(merged, "POST_ID_DECREMENT_TIME_BUDGET_SECONDS", "").strip()

    if not band_id:
        raise ValueError("BAND_ID is required")
    if not start_date or (not end_date and not end_date_latest):
        raise ValueError("START_DATE and END_DATE are required")

    parsed_start = datetime.strptime(start_date, "%Y-%m-%d").date()
    if end_date_latest:
        tz = ZoneInfo(timezone)
        parsed_end = datetime.now(tz).date()
    else:
        parsed_end = datetime.strptime(end_date, "%Y-%m-%d").date()
    if parsed_start > parsed_end:
        raise ValueError("START_DATE must be earlier than or equal to END_DATE")

    # Auto-tune limits based on date range.
    if auto_limits:
        days = max(1, (parsed_end - parsed_start).days + 1)
        avg = max(1, avg_posts_per_day)
        target = days * avg
        target = max(auto_min, min(auto_max, target))
        buf = max(buffer_min, int(target * max(0.0, buffer_ratio)))
        feed_collect_max_urls = target
        max_recent_posts = target + buf

    # Auto-tune decrement-collect parameters based on date range (if not explicitly set).
    days = max(1, (parsed_end - parsed_start).days + 1)
    if not raw_decrement_max_attempts:
        # Heuristic: ~40 ids/day, 15 days -> ~600.
        post_id_decrement_max_attempts = max(200, min(5000, days * 40))
    else:
        post_id_decrement_max_attempts = int(raw_decrement_max_attempts)

    if not raw_decrement_time_budget:
        # Heuristic: 15 days -> ~1020s. Clamp to 3~60 minutes.
        # NOTE: Long ranges tend to require more time than scrolling-based collection; keep this generous to avoid premature stops.
        post_id_decrement_time_budget_seconds = max(180, min(43200, 120 + days * 60))
    else:
        post_id_decrement_time_budget_seconds = int(raw_decrement_time_budget)

    return AppConfig(
        band_id=band_id,
        start_date=parsed_start,
        end_date=parsed_end,
        end_date_latest=end_date_latest,
        keywords=keywords,
        authors=authors,
        author_match_mode=author_match_mode,
        output_dir=output_dir,
        timezone=timezone,
        access_token=e("BAND_ACCESS_TOKEN", ""),
        email=e("BAND_EMAIL", ""),
        password=e("BAND_PASSWORD", ""),
        login_url=e("BAND_LOGIN_URL", "https://auth.band.us") or "https://auth.band.us",
        base_url=e("BAND_BASE_URL", "https://band.us") or "https://band.us",
        browser=e("BAND_BROWSER", "chromium"),
        browser_headless=browser_headless,
        session_state_path=session_state_path,
        request_retry_count=request_retry_count,
        request_backoff_seconds=request_backoff_seconds,
        request_delay_seconds=request_delay_seconds,
        debug_dump_on_failure=debug_dump_on_failure,
        debug_dump_dir=debug_dump_dir,
        post_selectors=post_selectors,
        title_selectors=title_selectors,
        content_selectors=content_selectors,
        author_selectors=author_selectors,
        datetime_selectors=datetime_selectors,
        comment_selectors=comment_selectors,
        browser_collect_mode=browser_collect_mode,
        modal_selectors=modal_selectors,
        modal_close_selectors=modal_close_selectors,
        post_click_selectors=post_click_selectors,
        modal_max_posts=modal_max_posts,
        collect_until_range=collect_until_range,
        feed_collect_max_urls=max(1, feed_collect_max_urls),
        max_recent_posts=max(0, max_recent_posts),
        auto_limits=auto_limits,
        avg_posts_per_day=avg_posts_per_day,
        feed_collect_max_rounds=max(1, feed_collect_max_rounds),
        feed_collect_time_budget_seconds=max(1.0, feed_collect_time_budget_seconds),
        hybrid_failure_threshold=hybrid_failure_threshold,
        manual_assist_seconds=manual_assist_seconds,
        session_mode=session_mode,
        default_run_mode=default_run_mode,
        post_id_decrement_collect=post_id_decrement_collect,
        post_id_decrement_max_attempts=max(0, post_id_decrement_max_attempts),
        post_id_decrement_consecutive_fail=max(1, post_id_decrement_consecutive_fail),
        post_id_decrement_time_budget_seconds=max(30, post_id_decrement_time_budget_seconds),
    )
