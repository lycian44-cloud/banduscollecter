from __future__ import annotations

import logging
import os
import re
import time
from datetime import date, datetime, timedelta
from datetime import time as timeofday
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from playwright.sync_api import sync_playwright

from src.models import Attachment, Comment, Post


class BandMismatchError(RuntimeError):
    pass


class BrowserAutomationClient:
    def __init__(
        self,
        email: str,
        password: str,
        login_url: str,
        base_url: str,
        browser_name: str = "chromium",
        headless: bool = True,
        session_state_path: Path | None = None,
        request_delay_seconds: float = 0.7,
        debug_dump_on_failure: bool = True,
        debug_dump_dir: Path | None = None,
        post_selectors: list[str] | None = None,
        title_selectors: list[str] | None = None,
        content_selectors: list[str] | None = None,
        author_selectors: list[str] | None = None,
        datetime_selectors: list[str] | None = None,
        comment_selectors: list[str] | None = None,
        collect_mode: str = "hybrid",
        modal_selectors: list[str] | None = None,
        modal_close_selectors: list[str] | None = None,
        post_click_selectors: list[str] | None = None,
        modal_max_posts: int = 20,
        collect_until_range: bool = False,
        range_start_date: date | None = None,
        range_end_date: date | None = None,
        timezone_str: str = "Asia/Seoul",
        feed_collect_max_urls: int = 50000,
        max_recent_posts: int = 120,
        feed_collect_max_rounds: int = 500,
        feed_collect_time_budget_seconds: float = 3600.0,
        hybrid_failure_threshold: float = 0.35,
        manual_assist_seconds: int = 35,
        session_mode: str = "keep_playwright_open",
        default_run_mode: str = "safe_manual",
        logger: logging.Logger | None = None,
        post_id_decrement_collect: bool = False,
        post_id_decrement_max_attempts: int = 2000,
        post_id_decrement_consecutive_fail: int = 100,
        post_id_decrement_time_budget_seconds: int = 600,
    ) -> None:
        self.email = email
        self.password = password
        self.login_url = login_url
        self.base_url = base_url.rstrip("/")
        self.browser_name = browser_name
        self.headless = headless
        self.session_state_path = session_state_path
        self.request_delay_seconds = max(0.0, request_delay_seconds)
        self.debug_dump_on_failure = debug_dump_on_failure
        self.debug_dump_dir = debug_dump_dir or Path("output/debug")
        self.post_selectors = post_selectors or [
            "article._postMainWrap",
            "article.cContentsCard._postMainWrap",
            "[data-viewname='DPostListItemView']",
            "article",
        ]
        self.title_selectors = title_selectors or [".postTitle", ".title", "[class*='title']"]
        self.content_selectors = content_selectors or [".txtBody", ".postText", ".txt", ".content", "[class*='text']"]
        self.author_selectors = author_selectors or [".postWriterInfoWrap .text", ".author", ".name", "[class*='author']"]
        self.datetime_selectors = datetime_selectors or [
            ".postWriterInfoWrap time",
            "time.time",
            "time[title*='년']",
            "time",
            "[class*='time'] time",
        ]
        # Only these regions contain the *post* created time (excludes comment list times).
        self.post_header_time_root_selectors = [
            ".postWriterInfoWrap",
            "[data-viewname='DPostView'] .postWriterInfoWrap",
            "[data-viewname='DPostView'] .cPostHeader",
            ".cPostHeader",
            ".postHead",
            "[data-viewname='DPostView'] .postHead",
        ]
        self.comment_selectors = comment_selectors or [
            "[data-viewname='DCommentListCollectionView'] [data-comment-key]",
            ".sCommentList [data-comment-key]",
            ".sCommentList li",
            ".commentList li",
        ]
        self.collect_mode = collect_mode
        self.modal_selectors = modal_selectors or [
            ".uDialog",
            ".lyContents",
            "[data-viewname='DPostView']",
            ".cLayerContents",
            ".modal",
        ]
        self.modal_close_selectors = modal_close_selectors or [
            "button[aria-label='닫기']",
            ".uDialog button.close",
            ".btnClose",
            ".uButtonClose",
        ]
        self.post_click_selectors = post_click_selectors or ["a[href*='/post/']", ".postBody", ".postMain", ".cContentsCard"]
        self.modal_max_posts = max(1, modal_max_posts)
        self.collect_until_range = collect_until_range
        self.range_start_date = range_start_date
        self.range_end_date = range_end_date
        self.timezone_str = timezone_str or "Asia/Seoul"
        self.feed_collect_max_urls = max(1, feed_collect_max_urls)
        self.max_recent_posts = max(0, int(max_recent_posts))
        self.feed_collect_max_rounds = max(1, feed_collect_max_rounds)
        self.feed_collect_time_budget_seconds = max(1.0, feed_collect_time_budget_seconds)
        self.hybrid_failure_threshold = max(0.0, min(1.0, hybrid_failure_threshold))
        self.manual_assist_seconds = max(5, manual_assist_seconds)
        self.session_mode = session_mode
        self.default_run_mode = default_run_mode
        self.post_id_decrement_collect = bool(post_id_decrement_collect)
        self.post_id_decrement_max_attempts = max(0, int(post_id_decrement_max_attempts))
        self.post_id_decrement_consecutive_fail = max(1, int(post_id_decrement_consecutive_fail))
        self.post_id_decrement_time_budget_seconds = max(30, int(post_id_decrement_time_budget_seconds))
        # Slow Band SPA: wait for content, not just DOMContentLoaded.
        self.navigation_timeout_ms = max(
            5_000, int((os.getenv("BAND_NAVIGATION_TIMEOUT_MS") or "30000").strip() or "30000")
        )
        self.feed_ready_timeout_seconds = max(
            3.0, float((os.getenv("BAND_FEED_READY_TIMEOUT_SECONDS") or "25").strip() or "25")
        )
        self.detail_ready_timeout_seconds = max(
            3.0, float((os.getenv("BAND_DETAIL_READY_TIMEOUT_SECONDS") or "20").strip() or "20")
        )
        self._playwright = None
        self._browser = None
        self._context = None
        # When post_id decrement recovers from a dead Playwright session, we swap the feed tab;
        # fetch_posts uses this for gap-probe + safe close.
        self._feed_page_for_cleanup = None
        # Use the pipeline/collector logger if provided so diagnostics land in run_log.txt.
        self._logger = logger or logging.getLogger(__name__)
        # Diagnostics for feed URL collection (used by pipeline summary/logs).
        self.last_feed_collect_reason: str = ""
        self.last_feed_range_reached: bool = False
        self.last_feed_oldest_seen: datetime | None = None
        self.last_feed_newest_seen: datetime | None = None
        self.last_feed_collected_urls: int = 0
        self.last_feed_rounds: int = 0
        self.last_feed_stable_rounds: int = 0
        self.last_gap_probe_added_posts: int = 0
        self.last_gap_probe_tried: int = 0
        self.last_gap_probe_in_range: int = 0
        self.last_gap_probe_not_found: int = 0
        self.last_gap_probe_blocked: int = 0
        self.last_post_id_decrement_reason: str = ""
        self.last_post_id_decrement_start_id: int | None = None
        self.last_post_id_decrement_tried: int = 0
        self.last_post_id_decrement_success: int = 0
        self.last_post_id_decrement_in_range: int = 0
        self.last_post_id_decrement_not_found: int = 0
        self.last_post_id_decrement_blocked: int = 0
        self.last_post_id_decrement_consecutive_fail: int = 0

    def active_request_api(self):
        """수집에 사용한 BrowserContext와 동일 세션의 APIRequestContext (이미지 등 재요청용)."""
        if self._context is None:
            return None
        return self._context.request

    def available(self) -> bool:
        has_saved_session = bool(self.session_state_path and self.session_state_path.exists())
        return bool((self.email and self.password) or has_saved_session)

    def fetch_posts(self, band_id: str) -> list[Post]:
        has_saved_session = bool(self.session_state_path and self.session_state_path.exists())
        if not self.available() and not has_saved_session:
            return []
        if self.default_run_mode == "safe_manual" and not has_saved_session:
            raise RuntimeError("safe_manual 모드에서는 수동 로그인 세션이 필요합니다. 먼저 python -m src.tools.manual_login 실행")

        posts: list[Post] = []
        self._feed_page_for_cleanup = None
        self._init_runtime()
        page = self._context.new_page()

        opened_with_session = self._try_open_posts(page, band_id)
        if not opened_with_session and has_saved_session:
            # Retry once with a full ready-wait (Band SPA can be slow after cold start).
            self._goto(page, f"{self.base_url}/band/{band_id}/post")
            opened_with_session = self._wait_for_post_cards(page)
            if not opened_with_session:
                self._dump_page_debug(page, "session_open_failed")
                if self.default_run_mode in {"safe_manual", "strict_attach"}:
                    raise RuntimeError(
                        "저장 세션으로 대상 밴드 게시글 목록을 불러오지 못했습니다. "
                        f"(대기 {self.feed_ready_timeout_seconds:.0f}초 후에도 카드 없음) "
                        "수동 로그인으로 세션을 다시 저장하거나 BAND_FEED_READY_TIMEOUT_SECONDS를 늘려보세요."
                    )
        elif not opened_with_session:
            if self.default_run_mode == "strict_attach":
                raise RuntimeError("strict_attach 모드에서는 자동 로그인을 시도하지 않습니다. 수동 로그인 세션이 필요합니다.")
            if self.default_run_mode == "safe_manual":
                raise RuntimeError("safe_manual 모드에서는 자동 로그인을 시도하지 않습니다. 수동 로그인 세션이 필요합니다.")
            else:
                self._login(page)
                self._save_session_state(self._context)
                self._goto(page, f"{self.base_url}/band/{band_id}/post")
                if not self._wait_for_post_cards(page):
                    self._dump_page_debug(page, "after_login")
                    raise RuntimeError(
                        "로그인 후 밴드 게시글 목록을 불러오지 못했습니다. "
                        f"(대기 {self.feed_ready_timeout_seconds:.0f}초 후에도 카드 없음)"
                    )

        if self.collect_mode in {"modal", "hybrid", "manual"}:
            posts = self._collect_via_modal(page, band_id)
            if not posts and self.collect_mode == "hybrid":
                posts = self._collect_from_list(page, band_id)
        else:
            posts = self._collect_from_list(page, band_id)

        posts = self._deduplicate_posts(posts)

        # Optional: post_id gap probe to reduce omissions when feed jumps.
        # Runs only for range collection so it stays bounded and purposeful.
        probe_page = self._feed_page_for_cleanup or page
        if self.collect_until_range and self.range_start_date is not None and posts:
            try:
                added = self._gap_probe_missing_posts(probe_page, band_id, posts)
                if added:
                    posts.extend(added)
                    posts = self._deduplicate_posts(posts)
            except Exception:  # noqa: BLE001
                # Probe is best-effort; never fail the whole run.
                pass

        if self.request_delay_seconds:
            time.sleep(self.request_delay_seconds)
        for pg in (self._feed_page_for_cleanup, page):
            if pg is not None:
                try:
                    pg.close()
                except Exception:  # noqa: BLE001
                    pass
        self._feed_page_for_cleanup = None
        # 브라우저 종료는 BandCollector / main / collect_pipeline에서
        # download_post_images 이후에 shutdown_browser()로 처리한다.
        return posts

    def _pick_gap_threshold(self, n_posts: int) -> int:
        # Dynamic default to avoid over-triggering on small deletions.
        if n_posts < 50:
            return 200
        if n_posts < 200:
            return 500
        return 2000

    def _is_within_range(self, created_at: datetime) -> bool:
        tz = ZoneInfo(self.timezone_str)
        ca = created_at
        if ca.tzinfo is None:
            ca = ca.replace(tzinfo=tz)
        else:
            ca = ca.astimezone(tz)
        start_ok = True
        end_ok = True
        if self.range_start_date is not None:
            start_dt = datetime.combine(self.range_start_date, timeofday.min).replace(tzinfo=tz)
            start_ok = ca >= start_dt
        if self.range_end_date is not None:
            end_dt = datetime.combine(self.range_end_date, timeofday.max).replace(tzinfo=tz)
            end_ok = ca <= end_dt
        return bool(start_ok and end_ok)

    def _gap_probe_missing_posts(self, page, band_id: str, posts: list[Post]) -> list[Post]:
        """Detect large gaps in numeric post_id and probe a few candidates to reduce omissions."""

        # Reset stats.
        self.last_gap_probe_added_posts = 0
        self.last_gap_probe_tried = 0
        self.last_gap_probe_in_range = 0
        self.last_gap_probe_not_found = 0
        self.last_gap_probe_blocked = 0

        numeric_ids: list[int] = []
        created_by_id: dict[int, datetime] = {}
        existing: set[str] = set()
        for p in posts:
            pid = (p.post_id or "").strip()
            if pid:
                existing.add(pid)
            if pid.isdigit():
                n = int(pid)
                numeric_ids.append(n)
                if p.created_at is not None:
                    created_by_id[n] = p.created_at
        if len(numeric_ids) < 3:
            return []

        numeric_ids = sorted(set(numeric_ids), reverse=True)  # newest -> oldest (typically)
        threshold = self._pick_gap_threshold(len(numeric_ids))
        self._logger.info("post_id gap probe: enabled threshold=%s ids=%s", threshold, len(numeric_ids))

        gaps: list[tuple[int, int, int, str]] = []  # (newer, older, id_gap, reason)

        # 1) Large numeric ID gaps.
        for a, b in zip(numeric_ids, numeric_ids[1:], strict=False):
            if a <= b:
                continue
            id_gap = a - b
            if id_gap >= threshold:
                gaps.append((a, b, id_gap, "id_gap"))

        # 2) Date gaps with small id gaps (feed can jump dates without huge id jumps).
        # If two adjacent collected posts in id-space are far apart in time,
        # probe within their id interval even when id_gap is small.
        tz = ZoneInfo(self.timezone_str)
        def _as_tz(dt: datetime) -> datetime:
            return dt.replace(tzinfo=tz) if dt.tzinfo is None else dt.astimezone(tz)

        date_gap_hours_threshold = 36.0
        min_id_gap_for_date_gap_probe = 25

        for a, b in zip(numeric_ids, numeric_ids[1:], strict=False):
            if a <= b:
                continue
            id_gap = a - b
            if id_gap < min_id_gap_for_date_gap_probe or id_gap >= threshold:
                continue
            da = created_by_id.get(a)
            db = created_by_id.get(b)
            if da is None or db is None:
                continue
            # a is typically newer than b
            hours = abs((_as_tz(da) - _as_tz(db)).total_seconds()) / 3600.0
            if hours >= date_gap_hours_threshold:
                gaps.append((a, b, id_gap, f"date_gap~{int(hours)}h"))

        if not gaps:
            self._logger.info("post_id gap probe: no gaps over threshold=%s", threshold)
            return []

        max_samples_per_gap = 20
        max_total_probes = 100
        time_budget_seconds = 60.0
        started_at = time.time()

        max_gap = max(g[2] for g in gaps)
        self._logger.warning(
            "post_id gaps detected: count=%s threshold=%s max_gap=%s (probe max %s per gap, total %s, budget %.0fs)",
            len(gaps),
            threshold,
            max_gap,
            max_samples_per_gap,
            max_total_probes,
            time_budget_seconds,
        )

        added: list[Post] = []
        total_tried = 0

        for newer, older, gap, reason in gaps:
            if total_tried >= max_total_probes or (time.time() - started_at) > time_budget_seconds:
                break

            # Sample uniformly within (older, newer).
            span = max(0, (newer - 1) - (older + 1) + 1)
            if span <= 0:
                continue

            samples = min(max_samples_per_gap, span, max_total_probes - total_tried)
            if samples <= 0:
                continue

            consecutive_404 = 0
            tried_in_gap = 0
            found_in_gap = 0
            in_range_in_gap = 0

            for i in range(samples):
                if total_tried >= max_total_probes or (time.time() - started_at) > time_budget_seconds:
                    break
                # Even spacing: avoid edges (already present)
                pos = int((i + 1) * (span + 1) / (samples + 1))
                candidate_id = (older + pos)
                if candidate_id <= older or candidate_id >= newer:
                    continue
                if str(candidate_id) in existing:
                    continue

                url = f"{self.base_url}/band/{band_id}/post/{candidate_id}"
                total_tried += 1
                tried_in_gap += 1
                self.last_gap_probe_tried += 1

                detail_page = page.context.new_page()
                try:
                    resp = self._goto(detail_page, url)
                    status = resp.status if resp is not None else None
                    if status == 404:
                        self.last_gap_probe_not_found += 1
                        consecutive_404 += 1
                        if consecutive_404 >= 10:
                            break
                        continue

                    # If we got redirected to login, treat as blocked.
                    cur = (detail_page.url or "").lower()
                    if "auth.band.us" in cur or "/login" in cur:
                        self.last_gap_probe_blocked += 1
                        break

                    # Build full post from detail.
                    post = self._build_post_from_detail_page(page, url, band_id, int(candidate_id))
                    found_in_gap += 1
                    consecutive_404 = 0

                    if post.post_id and post.post_id.isdigit():
                        existing.add(post.post_id)
                    else:
                        existing.add(str(candidate_id))

                    if post.created_at is not None and self._is_within_range(post.created_at):
                        added.append(post)
                        in_range_in_gap += 1
                        self.last_gap_probe_in_range += 1
                    else:
                        # still counts as found; out-of-range is ignored
                        pass
                except Exception:  # noqa: BLE001
                    # Treat as not-found-ish but do not spam; keep going.
                    self.last_gap_probe_not_found += 1
                    consecutive_404 += 1
                    if consecutive_404 >= 10:
                        break
                finally:
                    try:
                        detail_page.close()
                    except Exception:  # noqa: BLE001
                        pass

            self._logger.info(
                "gap probe: newer=%s older=%s gap=%s reason=%s tried=%s found=%s in_range=%s",
                newer,
                older,
                gap,
                reason,
                tried_in_gap,
                found_in_gap,
                in_range_in_gap,
            )

        self.last_gap_probe_added_posts = len(added)
        self._logger.info(
            "gap probe summary: tried=%s added=%s in_range=%s not_found=%s blocked=%s",
            self.last_gap_probe_tried,
            self.last_gap_probe_added_posts,
            self.last_gap_probe_in_range,
            self.last_gap_probe_not_found,
            self.last_gap_probe_blocked,
        )
        return added

    def _init_runtime(self) -> None:
        if self._playwright is None:
            self._playwright = sync_playwright().start()
        if self._browser is None:
            browser_launcher = getattr(self._playwright, self.browser_name, self._playwright.chromium)
            effective_headless = self.headless and self.collect_mode == "list"
            self._browser = browser_launcher.launch(headless=effective_headless)
        if self._context is None:
            self._context = self._new_context(self._browser)

    def shutdown(self) -> None:
        try:
            if self._context is not None:
                self._context.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            if self._browser is not None:
                self._browser.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            if self._playwright is not None:
                self._playwright.stop()
        except Exception:  # noqa: BLE001
            pass
        self._context = None
        self._browser = None
        self._playwright = None

    @staticmethod
    def _is_browser_connection_error(exc: BaseException) -> bool:
        msg = str(exc).lower()
        needles = (
            "connection closed",
            "target closed",
            "browser has been closed",
            "browsercontext.new_page",
            "econnreset",
            "broken pipe",
        )
        return any(n in msg for n in needles)

    def _recover_browser_session(self, band_id: str):
        """Full Playwright restart after driver disconnect (long post_id decrement runs)."""
        self._logger.warning("playwright: 세션/브라우저 재시작 (band=%s, driver 끊김 복구)", band_id)
        self.shutdown()
        self._init_runtime()
        feed = self._context.new_page()
        if not self._try_open_posts(feed, band_id):
            self._goto(feed, f"{self.base_url}/band/{band_id}/post")
            if not self._wait_for_post_cards(feed):
                self._logger.warning(
                    "playwright recovery: feed still empty after %ss",
                    self.feed_ready_timeout_seconds,
                )
        if self.session_state_path:
            try:
                self._save_session_state(self._context)
            except Exception:  # noqa: BLE001
                pass
        return feed

    @staticmethod
    def _deduplicate_posts(posts: list[Post]) -> list[Post]:
        uniq: list[Post] = []
        seen: set[str] = set()
        for post in posts:
            key = post.post_url or post.post_id
            if key in seen:
                continue
            seen.add(key)
            uniq.append(post)
        return uniq

    def _collect_from_list(self, page, band_id: str) -> list[Post]:
        posts: list[Post] = []
        if not self._ensure_post_cards_loaded(page, target_count=1):
            self._dump_page_debug(page, "posts_not_found")
            return posts
        max_items = self.feed_collect_max_urls if self.collect_until_range else self.modal_max_posts
        if self.max_recent_posts > 0:
            max_items = min(max_items, self.max_recent_posts)
        i = 0
        while i < max_items:
            if not self._ensure_post_cards_loaded(page, target_count=i + 1):
                break
            try:
                post_elements = self._locate_post_elements(page)
                node = post_elements.nth(i)
                posts.append(self._build_post_from_scope(node, band_id, i, "list", page))
                if self.collect_until_range and self.range_start_date is not None and posts:
                    if self._created_before_range_start(posts[-1].created_at):
                        break
            except Exception:  # noqa: BLE001
                pass
            i += 1
        return posts

    def _collect_via_modal(self, page, band_id: str) -> list[Post]:
        if not self._ensure_post_cards_loaded(page, target_count=1):
            self._dump_page_debug(page, "posts_not_found")
            return []

        if self.collect_until_range and self.range_start_date is not None:
            if self.post_id_decrement_collect:
                return self._collect_via_post_id_decrement(page, band_id)
            return self._collect_via_modal_until_range(page, band_id)

        if self.collect_until_range:
            # `FEED_COLLECT_MAX_URLS` is treated as a target count of recent posts to follow.
            # We add a buffer to absorb virtual scroll / render variance and reduce misses.
            target = max(1, int(self.feed_collect_max_urls))
            buffer = min(5000, max(200, int(target * 0.30)))
            url_cap = target + buffer
        else:
            url_cap = self.modal_max_posts
        if self.max_recent_posts > 0:
            url_cap = min(url_cap, self.max_recent_posts)
        urls = self._collect_post_urls_from_feed(page, band_id, url_cap)
        posts: list[Post] = []
        failed = 0
        for idx, url in enumerate(urls):
            try:
                post = self._build_post_from_detail_page(page, url, band_id, idx)
                posts.append(post)
            except Exception:  # noqa: BLE001
                failed += 1
                continue

        total = max(1, len(urls))
        failure_rate = failed / total
        if self.collect_mode == "hybrid" and failure_rate >= self.hybrid_failure_threshold:
            posts.extend(self._manual_assist_collect(page, band_id, existing_ids={p.post_id for p in posts}))
        elif self.collect_mode == "manual":
            posts.extend(self._manual_assist_collect(page, band_id, existing_ids={p.post_id for p in posts}))
        return posts

    def _extract_latest_post_id(self, page, band_id: str) -> int | None:
        """Best-effort: extract the newest post_id from the first visible card."""
        try:
            cards = self._locate_post_elements(page)
            if cards.count() <= 0:
                return None
            card = cards.nth(0)
            # Prefer href parsing.
            link = card.locator("a[href*='/post/']")
            href = (link.first.get_attribute("href") or "").strip() if link.count() > 0 else ""
            if href.startswith("/"):
                href = f"{self.base_url}{href}"
            if href:
                parsed = urlparse(href)
                m = re.search(r"/band/(\d+)/post/(\d+)", parsed.path)
                if m and m.group(1) == band_id:
                    return int(m.group(2))
            # Fallback to data-post-key.
            key = (card.get_attribute("data-post-key") or "").strip()
            if key.isdigit():
                return int(key)
        except Exception:  # noqa: BLE001
            return None
        return None

    def _collect_via_post_id_decrement(self, page, band_id: str) -> list[Post]:
        """Collect by opening post/{id} from newest id downwards.

        This bypasses feed scroll jumps; it can be slower when many IDs are deleted/private,
        so we enforce max_attempts / consecutive_fail / time_budget.
        """
        tz = ZoneInfo(self.timezone_str)
        start_dt = datetime.combine(self.range_start_date, timeofday.min).replace(tzinfo=tz)
        # Stop rule (gap-based):
        # After we have seen at least one post at/after START_DATE, if we observe a jump of >= 1 day
        # into the past and the current post is already before START_DATE, stop.
        gap_stop_delta = timedelta(days=1)
        # Hard floor to prevent pathological runs if gap-stop never triggers (holiday/weekend gaps).
        hard_floor_dt = start_dt - timedelta(days=5)

        # Reset stats.
        self.last_post_id_decrement_reason = ""
        self.last_post_id_decrement_start_id = None
        self.last_post_id_decrement_tried = 0
        self.last_post_id_decrement_success = 0
        self.last_post_id_decrement_in_range = 0
        self.last_post_id_decrement_not_found = 0
        self.last_post_id_decrement_blocked = 0
        self.last_post_id_decrement_consecutive_fail = 0

        start_id = self._extract_latest_post_id(page, band_id)
        if start_id is None:
            self._logger.warning("post_id decrement: cannot determine latest post_id; fallback to modal range collect")
            return self._collect_via_modal_until_range(page, band_id)
        self.last_post_id_decrement_start_id = start_id

        max_attempts = self.post_id_decrement_max_attempts
        max_consecutive_fail = self.post_id_decrement_consecutive_fail
        time_budget = float(self.post_id_decrement_time_budget_seconds)
        started_at = time.time()

        self._logger.info(
            "post_id decrement: start_id=%s max_attempts=%s max_consecutive_fail=%s time_budget=%ss stop_before=%s",
            start_id,
            max_attempts,
            max_consecutive_fail,
            int(time_budget),
            hard_floor_dt.date(),
        )

        posts: list[Post] = []
        seen_ids: set[str] = set()
        newest_seen: datetime | None = None
        oldest_seen: datetime | None = None
        prev_created_at: datetime | None = None
        saw_at_or_after_start = False
        feed_page = page
        # Long runs: allow several full browser restarts if the Chromium driver drops.
        recover_remaining = max(5, min(12, max_attempts // 400 or 1))

        def _as_tz(dt: datetime) -> datetime:
            return dt.replace(tzinfo=tz) if dt.tzinfo is None else dt.astimezone(tz)

        step = 0
        while step < max_attempts:
            if time.time() - started_at > time_budget:
                self.last_post_id_decrement_reason = "time_budget"
                break

            candidate_id = start_id - step
            url = f"{self.base_url}/band/{band_id}/post/{candidate_id}"
            self.last_post_id_decrement_tried += 1

            try:
                # Single tab per post (avoids double new_page + halves driver churn on long ranges).
                post = self._build_post_from_detail_page(feed_page, url, band_id, candidate_id)
            except Exception as exc:  # noqa: BLE001
                if self._is_browser_connection_error(exc):
                    self._logger.warning("post_id decrement: Playwright 연결 끊김 (%s), 복구 시도 남음=%s", exc, recover_remaining)
                    self.last_post_id_decrement_tried -= 1
                    if recover_remaining <= 0:
                        self.last_post_id_decrement_reason = "playwright_disconnect"
                        break
                    recover_remaining -= 1
                    try:
                        feed_page = self._recover_browser_session(band_id)
                        self._feed_page_for_cleanup = feed_page
                    except Exception as rec_exc:  # noqa: BLE001
                        self._logger.warning("post_id decrement: 브라우저 복구 실패: %s", rec_exc)
                        self.last_post_id_decrement_reason = "playwright_recovery_failed"
                        break
                    continue

                msg = str(exc).lower()
                if "redirect" in msg or "mismatch" in msg or "feed" in msg:
                    self.last_post_id_decrement_not_found += 1
                    self.last_post_id_decrement_consecutive_fail += 1
                    if self.last_post_id_decrement_consecutive_fail >= max_consecutive_fail:
                        self.last_post_id_decrement_reason = "consecutive_fail"
                        break
                    step += 1
                    continue

                if "auth" in msg or "login" in msg:
                    self.last_post_id_decrement_blocked += 1
                    self.last_post_id_decrement_consecutive_fail += 1
                    if self.last_post_id_decrement_consecutive_fail >= max_consecutive_fail:
                        self.last_post_id_decrement_reason = "consecutive_fail"
                        break
                    step += 1
                    continue

                self.last_post_id_decrement_not_found += 1
                self.last_post_id_decrement_consecutive_fail += 1
                if self.last_post_id_decrement_consecutive_fail >= max_consecutive_fail:
                    self.last_post_id_decrement_reason = "consecutive_fail"
                    break
                step += 1
                continue

            self.last_post_id_decrement_success += 1
            self.last_post_id_decrement_consecutive_fail = 0

            if post.post_id and post.post_id in seen_ids:
                step += 1
                continue
            if post.post_id:
                seen_ids.add(post.post_id)

            if post.created_at is not None:
                ca = _as_tz(post.created_at)
                newest_seen = post.created_at if newest_seen is None or ca > _as_tz(newest_seen) else newest_seen
                oldest_seen = post.created_at if oldest_seen is None or ca < _as_tz(oldest_seen) else oldest_seen

                if ca >= start_dt:
                    saw_at_or_after_start = True

                if prev_created_at is not None:
                    prev_ca = _as_tz(prev_created_at)
                    jumped = (prev_ca - ca) >= gap_stop_delta
                    if saw_at_or_after_start and ca < start_dt and jumped:
                        self.last_post_id_decrement_reason = "gap_stop"
                        break

                if ca < hard_floor_dt:
                    self.last_post_id_decrement_reason = "hard_floor"
                    break

                prev_created_at = post.created_at

                if self._is_within_range(post.created_at):
                    posts.append(post)
                    self.last_post_id_decrement_in_range += 1

            if self.request_delay_seconds:
                time.sleep(self.request_delay_seconds)

            step += 1

        if not self.last_post_id_decrement_reason:
            self.last_post_id_decrement_reason = "max_attempts"

        # Set feed-level diagnostics too (so pipeline logs show something meaningful).
        self.last_feed_collect_reason = f"post_id_decrement:{self.last_post_id_decrement_reason}"
        self.last_feed_range_reached = self.last_post_id_decrement_reason in {"gap_stop", "hard_floor", "range_reached"}
        self.last_feed_oldest_seen = oldest_seen
        self.last_feed_newest_seen = newest_seen
        self.last_feed_collected_urls = len(seen_ids)
        self.last_feed_rounds = self.last_post_id_decrement_tried
        self.last_feed_stable_rounds = self.last_post_id_decrement_consecutive_fail

        self._logger.info(
            "post_id decrement summary: reason=%s tried=%s success=%s in_range=%s not_found=%s blocked=%s consecutive_fail=%s oldest_seen=%s newest_seen=%s",
            self.last_post_id_decrement_reason,
            self.last_post_id_decrement_tried,
            self.last_post_id_decrement_success,
            self.last_post_id_decrement_in_range,
            self.last_post_id_decrement_not_found,
            self.last_post_id_decrement_blocked,
            self.last_post_id_decrement_consecutive_fail,
            oldest_seen,
            newest_seen,
        )
        return posts

    def _collect_via_modal_until_range(self, page, band_id: str) -> list[Post]:
        """Range-first modal collection.

        Instead of collecting lots of URLs upfront (which can stall when feed cards stop growing),
        we walk feed cards by index, open each in a modal, and stop once we confirm we reached
        START_DATE. This uses 'open modal' itself as a reliable lazy-load trigger and avoids
        opening posts far outside the requested range.
        """

        tz = ZoneInfo(self.timezone_str)
        start_dt = (
            datetime.combine(self.range_start_date, timeofday.min).replace(tzinfo=tz)
            if self.range_start_date is not None
            else None
        )
        range_end = self.range_end_date
        end_dt = datetime.combine(range_end, timeofday.max).replace(tzinfo=tz) if range_end is not None else None
        today = datetime.now(tz).date()
        end_is_past = bool(range_end is not None and range_end < today)

        def _as_tz(dt: datetime) -> datetime:
            if dt.tzinfo is None:
                return dt.replace(tzinfo=tz)
            return dt.astimezone(tz)

        def extract_created_at_from_card(card) -> datetime | None:
            try:
                created_text = self._extract_post_created_text(card)
                if not (created_text or "").strip():
                    return None
                return self._parse_datetime(created_text)
            except Exception:  # noqa: BLE001
                return None

        def extract_url_from_card(card) -> str:
            try:
                link = card.locator("a[href*='/post/']")
                href = (link.first.get_attribute("href") or "").strip() if link.count() > 0 else ""
            except Exception:  # noqa: BLE001
                href = ""
            if not href:
                try:
                    post_key = (card.get_attribute("data-post-key") or "").strip()
                except Exception:  # noqa: BLE001
                    post_key = ""
                if post_key:
                    return f"{self.base_url}/band/{band_id}/post/{post_key}"
                return ""
            if href.startswith("/"):
                href = f"{self.base_url}{href}"
            parsed = urlparse(href)
            match = re.search(r"/band/(\d+)/post/(\d+)", parsed.path)
            if not match or match.group(1) != band_id:
                return ""
            return f"{self.base_url}/band/{match.group(1)}/post/{match.group(2)}"

        # Best-effort seek to END_DATE region if the user asked for a past end date.
        if end_is_past and end_dt is not None:
            self._logger.info("modal range seek: end_date=%s (past) — fast scrolling to END_DATE region", range_end)
            started = time.time()
            seek_rounds = 0
            seek_stable = 0
            prev_count = -1
            while seek_rounds < self.feed_collect_max_rounds and time.time() - started <= self.feed_collect_time_budget_seconds:
                cards = self._locate_post_elements(page)
                count = cards.count()
                if count <= prev_count:
                    seek_stable += 1
                else:
                    seek_stable = 0
                prev_count = count

                hit = False
                for off in (1, 4, 8, 12):
                    idx = count - off
                    if idx < 0:
                        continue
                    dt = extract_created_at_from_card(cards.nth(idx))
                    if dt is None:
                        continue
                    if _as_tz(dt) <= end_dt:
                        hit = True
                        break
                if hit:
                    self._logger.info("modal range seek done: cards=%s rounds=%s stable=%s", count, seek_rounds, seek_stable)
                    break
                if seek_stable >= 60:
                    self._logger.info("modal range seek stop: cards stable too long cards=%s rounds=%s", count, seek_rounds)
                    break
                seek_rounds += 1
                self._scroll_feed_down(page)
                page.wait_for_timeout(650)

        # Caps: we still protect runtime with MAX_RECENT_POSTS when set.
        max_items = self.max_recent_posts if self.max_recent_posts > 0 else (self.feed_collect_max_urls + 500)
        max_items = max(1, int(max_items))

        posts: list[Post] = []
        seen_ids: set[str] = set()
        idx = 0
        rounds = 0
        stable_same_count = 0
        prev_card_count = -1
        newest_seen: datetime | None = None
        oldest_seen: datetime | None = None
        started_at = time.time()
        reload_attempts = 0
        last_reload_round = -999
        no_oldest_progress = 0
        last_oldest_marker: datetime | None = None

        # Reset diagnostics (filled before returning).
        self.last_feed_collect_reason = ""
        self.last_feed_range_reached = False
        self.last_feed_oldest_seen = None
        self.last_feed_newest_seen = None
        self.last_feed_collected_urls = 0
        self.last_feed_rounds = 0
        self.last_feed_stable_rounds = 0

        while idx < max_items and rounds < self.feed_collect_max_rounds:
            if time.time() - started_at > self.feed_collect_time_budget_seconds:
                self.last_feed_collect_reason = "time_budget"
                break

            cards = self._locate_post_elements(page)
            card_count = cards.count()
            if card_count <= prev_card_count:
                stable_same_count += 1
            else:
                stable_same_count = 0
            prev_card_count = card_count

            # If feed seems stuck (card count not growing), try a controlled reload/reopen.
            if stable_same_count in {35, 70} and reload_attempts < 2 and rounds - last_reload_round >= 20:
                reload_attempts += 1
                last_reload_round = rounds
                self._logger.warning(
                    "modal range guard: cards not growing — reload feed (attempt %s) idx=%s cards=%s rounds=%s",
                    reload_attempts,
                    idx,
                    card_count,
                    rounds,
                )
                try:
                    self._goto(page, f"{self.base_url}/band/{band_id}/post")
                    self._ensure_post_cards_loaded(page, target_count=1)
                    # After reload, jump scroll a bit to re-trigger lazy load.
                    self._kick_scroll(page)
                    page.wait_for_timeout(900)
                except Exception:  # noqa: BLE001
                    pass

            if idx >= card_count:
                # Need to load more cards.
                self._scroll_feed_down(page)
                page.wait_for_timeout(800)
                rounds += 1
                continue

            card = cards.nth(idx)
            idx += 1
            canonical_url = extract_url_from_card(card)

            # Quick skip for posts newer than END_DATE (past end date only), based on card time.
            if end_is_past and end_dt is not None:
                cdt = extract_created_at_from_card(card)
                if cdt is not None and _as_tz(cdt) > end_dt:
                    continue

            # If the card already shows an absolute created_at, we can stop without opening the post.
            # This prevents wasting time on posts far older than requested range when the feed "jumps".
            if start_dt is not None:
                cdt2 = extract_created_at_from_card(card)
                if cdt2 is not None and _as_tz(cdt2) < start_dt:
                    self.last_feed_range_reached = True
                    self.last_feed_collect_reason = "range_reached(card_time)"
                    oldest_seen = cdt2 if oldest_seen is None or _as_tz(cdt2) < _as_tz(oldest_seen) else oldest_seen
                    break

            try:
                # Prefer stability: open canonical detail URL in a new page.
                # (Some BAND layouts navigate the feed page on click; that breaks index walking.)
                if not canonical_url:
                    continue
                post = self._build_post_from_detail_page(page, canonical_url, band_id, idx)
                if post.post_id in seen_ids:
                    continue
                seen_ids.add(post.post_id)

                created = post.created_at
                if created is not None:
                    created_tz = _as_tz(created)
                    newest_seen = created if newest_seen is None or created_tz > _as_tz(newest_seen) else newest_seen
                    prev_oldest = oldest_seen
                    oldest_seen = created if oldest_seen is None or created_tz < _as_tz(oldest_seen) else oldest_seen

                    # Track whether we are making progress toward older posts.
                    if oldest_seen is not None:
                        if last_oldest_marker is None or _as_tz(oldest_seen) < _as_tz(last_oldest_marker):
                            last_oldest_marker = oldest_seen
                            no_oldest_progress = 0
                        else:
                            # oldest didn't get older on this post
                            no_oldest_progress += 1

                    # Stop once we reached before START_DATE (range reached).
                    if start_dt is not None and created_tz < start_dt:
                        self.last_feed_range_reached = True
                        self.last_feed_collect_reason = "range_reached"
                        break

                posts.append(post)

                if len(posts) % 10 == 0:
                    self._logger.info(
                        "modal range collect: posts=%s idx=%s cards=%s rounds=%s stable_cards=%s oldest_seen=%s newest_seen=%s",
                        len(posts),
                        idx,
                        card_count,
                        rounds,
                        stable_same_count,
                        oldest_seen,
                        newest_seen,
                    )

            except Exception:  # noqa: BLE001
                continue

            # If oldest_seen stops getting older for a long time, try reload/kick.
            if (
                no_oldest_progress in {20, 40}
                and reload_attempts < 2
                and rounds - last_reload_round >= 15
                and time.time() - started_at > 30
            ):
                reload_attempts += 1
                last_reload_round = rounds
                self._logger.warning(
                    "modal range guard: oldest not progressing — reload feed (attempt %s) no_oldest_progress=%s oldest_seen=%s posts=%s idx=%s cards=%s rounds=%s",
                    reload_attempts,
                    no_oldest_progress,
                    oldest_seen,
                    len(posts),
                    idx,
                    card_count,
                    rounds,
                )
                try:
                    self._goto(page, f"{self.base_url}/band/{band_id}/post")
                    self._ensure_post_cards_loaded(page, target_count=1)
                    self._kick_scroll(page)
                    page.wait_for_timeout(900)
                except Exception:  # noqa: BLE001
                    pass

            # If we're completely stuck, stop with explicit reason.
            if stable_same_count >= 80 and time.time() - started_at > 60:
                self.last_feed_collect_reason = "stalled_no_growth"
                break

        # Fill diagnostics snapshot for pipeline logs.
        self.last_feed_collected_urls = len(seen_ids)
        self.last_feed_rounds = rounds
        self.last_feed_stable_rounds = stable_same_count
        self.last_feed_oldest_seen = oldest_seen
        self.last_feed_newest_seen = newest_seen
        if not self.last_feed_collect_reason:
            if idx >= max_items:
                self.last_feed_collect_reason = "max_items"
            elif rounds >= self.feed_collect_max_rounds:
                self.last_feed_collect_reason = "max_rounds"
            else:
                self.last_feed_collect_reason = "unknown"
        self._logger.info(
            "modal range collect summary: reason=%s range_reached=%s posts=%s unique=%s rounds=%s stable_cards=%s oldest_seen=%s newest_seen=%s",
            self.last_feed_collect_reason,
            self.last_feed_range_reached,
            len(posts),
            len(seen_ids),
            rounds,
            stable_same_count,
            oldest_seen,
            newest_seen,
        )

        return posts

    def _collect_post_urls_from_feed(self, page, band_id: str, limit: int) -> list[str]:
        """Collect post detail URLs by iterating feed cards in order.

        Previous implementation scanned all `a[href*='/post/']` on every round. Band uses
        virtual scroll and re-renders DOM, which can reorder links and cause early stop
        when `stagnant` triggers. We instead walk post cards by index, and scroll to
        load older cards, maximizing completeness.
        """

        tz = ZoneInfo(self.timezone_str)
        range_end = self.range_end_date
        end_dt = datetime.combine(range_end, timeofday.max).replace(tzinfo=tz) if range_end is not None else None
        today = datetime.now(tz).date()
        end_is_past = bool(range_end is not None and range_end < today)

        def _as_tz(dt: datetime) -> datetime:
            if dt.tzinfo is None:
                return dt.replace(tzinfo=tz)
            return dt.astimezone(tz)

        def extract_created_at_from_card(card) -> datetime | None:
            try:
                created_text = self._extract_post_created_text(card)
                if not (created_text or "").strip():
                    return None
                return self._parse_datetime(created_text)
            except Exception:  # noqa: BLE001
                return None

        def extract_canonical_from_card(card) -> tuple[str, datetime | None]:
            try:
                link = card.locator("a[href*='/post/']")
                href = (link.first.get_attribute("href") or "").strip() if link.count() > 0 else ""
            except Exception:  # noqa: BLE001
                href = ""
            if not href:
                # Fallback: some card wrappers can lose the anchor in virtual scroll;
                # try to reconstruct from post key if present.
                try:
                    post_key = (card.get_attribute("data-post-key") or "").strip()
                except Exception:  # noqa: BLE001
                    post_key = ""
                if post_key:
                    return f"{self.base_url}/band/{band_id}/post/{post_key}", extract_created_at_from_card(card)
                return "", None
            if href.startswith("/"):
                href = f"{self.base_url}{href}"
            parsed = urlparse(href)
            match = re.search(r"/band/(\d+)/post/(\d+)", parsed.path)
            if not match:
                return "", None
            if match.group(1) != band_id:
                return "", None
            return f"{self.base_url}/band/{match.group(1)}/post/{match.group(2)}", extract_created_at_from_card(card)

        collected: list[str] = []
        seen: set[str] = set()
        until_range = bool(self.collect_until_range and self.range_start_date is not None)
        started_at = time.time()
        max_rounds = self.feed_collect_max_rounds if until_range else 220
        time_budget = self.feed_collect_time_budget_seconds if until_range else 240.0
        stable_rounds = 0
        stable_limit = 120 if until_range else 30
        rounds = 0
        next_index = 0
        prev_card_count = -1
        last_peek_size = 0
        peek_none = 0
        peek_ok = 0
        newest_seen: datetime | None = None
        oldest_card_seen: datetime | None = None
        stop_reason = ""
        no_growth_rounds = 0
        prev_progress_size = 0
        prev_progress_cards = 0

        # Ensure at least one card is visible.
        self._ensure_post_cards_loaded(page, target_count=1)

        # Fast seek: if END_DATE is in the past, quickly scroll down until we see posts
        # around END_DATE, then start precise collection from that region.
        if until_range and end_is_past and end_dt is not None:
            self._logger.info("feed seek: end_date=%s (past) — fast scrolling to END_DATE region", range_end)
            seek_rounds = 0
            seek_stable = 0
            seek_prev_count = -1
            while seek_rounds < max_rounds and time.time() - started_at <= time_budget:
                cards = self._locate_post_elements(page)
                card_count = cards.count()
                if card_count <= seek_prev_count:
                    seek_stable += 1
                else:
                    seek_stable = 0
                seek_prev_count = card_count

                # sample oldest cards currently loaded (near bottom)
                hit = False
                sample_offsets = (1, 4, 8, 12)
                for off in sample_offsets:
                    idx = card_count - off
                    if idx < 0:
                        continue
                    dt = extract_created_at_from_card(cards.nth(idx))
                    if dt is None:
                        continue
                    if _as_tz(dt) <= end_dt:
                        hit = True
                        break
                if hit:
                    self._logger.info(
                        "feed seek done: cards=%s rounds=%s stable=%s — start precise collect",
                        card_count,
                        seek_rounds,
                        seek_stable,
                    )
                    break
                if seek_stable >= 60:
                    self._logger.info("feed seek stop: cards stable too long cards=%s rounds=%s", card_count, seek_rounds)
                    break
                seek_rounds += 1
                self._scroll_feed_down(page)
                page.wait_for_timeout(650)

            # reset index-based collection state for the current region
            next_index = 0
            prev_card_count = -1
            stable_rounds = 0

        def _range_reached_by_card(created_at: datetime | None) -> bool:
            if created_at is None:
                return False
            return self._created_before_range_start(created_at)

        def _refresh_oldest_card_seen(cards_locator) -> None:
            nonlocal oldest_card_seen
            try:
                c = cards_locator.count()
                if c <= 0:
                    return
                # bottom-most card currently loaded (oldest visible in DOM)
                dt = extract_created_at_from_card(cards_locator.nth(c - 1))
                if dt is None:
                    return
                oldest_card_seen = dt
            except Exception:  # noqa: BLE001
                return

        def _diagnose_range_reached(page_for_peek, collected_urls: list[str], cards_locator) -> tuple[bool, datetime | None]:
            """Best-effort range reached check.

            Prefer card-created time on the last card (cheap). If not available, fall back
            to opening a few oldest collected URLs to peek created_at (expensive).
            """
            _refresh_oldest_card_seen(cards_locator)
            if _range_reached_by_card(oldest_card_seen):
                return True, oldest_card_seen

            if not collected_urls:
                return False, oldest_card_seen

            # Expensive fallback: peek a few oldest URLs (tail of collected list).
            samples: list[str] = []
            for u in (collected_urls[-1], collected_urls[max(0, len(collected_urls) - 3)], collected_urls[max(0, len(collected_urls) - 5)]):
                if u and u not in samples:
                    samples.append(u)
            best_oldest: datetime | None = None
            for u in samples[:3]:
                dt = self._peek_post_created_at(page_for_peek, u)
                if dt is None:
                    continue
                if best_oldest is None or dt < best_oldest:
                    best_oldest = dt
                if self._created_before_range_start(dt):
                    return True, dt
            return False, best_oldest or oldest_card_seen

        while len(collected) < limit and rounds < max_rounds:
            if time.time() - started_at > time_budget:
                stop_reason = "time_budget"
                reached, oldest = (False, oldest_card_seen)
                if until_range:
                    reached, oldest = _diagnose_range_reached(page, collected, self._locate_post_elements(page))
                self.last_feed_range_reached = reached
                self.last_feed_oldest_seen = oldest
                self.last_feed_newest_seen = newest_seen
                self.last_feed_collect_reason = stop_reason
                self.last_feed_collected_urls = len(collected)
                self.last_feed_rounds = rounds
                self.last_feed_stable_rounds = stable_rounds
                self._logger.info(
                    "feed url collect stop: time_budget reached collected=%s cards_index=%s rounds=%s stable=%s range_reached=%s oldest_seen=%s newest_seen=%s",
                    len(collected),
                    next_index,
                    rounds,
                    stable_rounds,
                    reached,
                    oldest,
                    newest_seen,
                )
                break

            cards = self._locate_post_elements(page)
            card_count = cards.count()
            _refresh_oldest_card_seen(cards)

            # Consume currently loaded cards.
            progressed = False
            missing_link = 0
            dup_seen = 0
            while next_index < card_count and len(collected) < limit:
                canonical, created_at = extract_canonical_from_card(cards.nth(next_index))
                next_index += 1
                if not canonical or canonical in seen:
                    if not canonical:
                        missing_link += 1
                    else:
                        dup_seen += 1
                    continue
                if end_is_past and end_dt is not None and created_at is not None:
                    if _as_tz(created_at) > end_dt:
                        # Skip posts newer than END_DATE when user asked for a past end range.
                        continue
                if created_at is not None:
                    newest_seen = created_at if newest_seen is None or created_at > newest_seen else newest_seen
                seen.add(canonical)
                collected.append(canonical)
                progressed = True

            # Periodic diagnostics.
            if rounds % 15 == 0:
                self._logger.info(
                    "feed url collect: collected=%s next_index=%s cards=%s rounds=%s stable=%s until_range=%s peek_ok=%s peek_none=%s newest_seen=%s oldest_card_seen=%s missing_link=%s dup_seen=%s",
                    len(collected),
                    next_index,
                    card_count,
                    rounds,
                    stable_rounds,
                    until_range,
                    peek_ok,
                    peek_none,
                    newest_seen,
                    oldest_card_seen,
                    missing_link,
                    dup_seen,
                )

            # Range stop heuristic (sample peek to avoid being blocked by relative time).
            if until_range and len(collected) - last_peek_size >= 25 and collected:
                last_peek_size = len(collected)
                samples = list(reversed(collected[-5:]))
                stop_by_range = False
                for u in samples:
                    dt = self._peek_post_created_at(page, u)
                    if dt is None:
                        peek_none += 1
                        continue
                    peek_ok += 1
                    if self._created_before_range_start(dt):
                        stop_by_range = True
                        break
                if stop_by_range:
                    stop_reason = "range_reached"
                    self.last_feed_range_reached = True
                    self.last_feed_oldest_seen = dt
                    self.last_feed_newest_seen = newest_seen
                    self.last_feed_collect_reason = stop_reason
                    self.last_feed_collected_urls = len(collected)
                    self.last_feed_rounds = rounds
                    self.last_feed_stable_rounds = stable_rounds
                    self._logger.info(
                        "feed url collect stop: reached range start collected=%s peek_ok=%s peek_none=%s oldest_seen=%s newest_seen=%s",
                        len(collected),
                        peek_ok,
                        peek_none,
                        dt,
                        newest_seen,
                    )
                    break

            # Need to scroll to load more cards.
            if card_count <= prev_card_count:
                stable_rounds += 1
            else:
                stable_rounds = 0
            prev_card_count = card_count

            if stable_rounds >= stable_limit:
                stop_reason = "stable"
                if until_range:
                    reached, oldest = _diagnose_range_reached(page, collected, cards)
                    if not reached and time.time() - started_at <= time_budget and rounds + 1 < max_rounds:
                        # Range not reached yet: do not stop on "stable". Force additional scroll attempts.
                        self._logger.info(
                            "feed url collect guard: stable but range NOT reached — continue scrolling collected=%s cards=%s stable_rounds=%s rounds=%s oldest_seen=%s newest_seen=%s",
                            len(collected),
                            card_count,
                            stable_rounds,
                            rounds,
                            oldest,
                            newest_seen,
                        )
                        stable_rounds = max(0, stable_limit - 10)
                    else:
                        self.last_feed_range_reached = reached
                        self.last_feed_oldest_seen = oldest
                        self.last_feed_newest_seen = newest_seen
                        self.last_feed_collect_reason = stop_reason
                        self.last_feed_collected_urls = len(collected)
                        self.last_feed_rounds = rounds
                        self.last_feed_stable_rounds = stable_rounds
                        self._logger.info(
                            "feed url collect stop: stable cards for too long collected=%s cards=%s stable_rounds=%s rounds=%s range_reached=%s oldest_seen=%s newest_seen=%s",
                            len(collected),
                            card_count,
                            stable_rounds,
                            rounds,
                            reached,
                            oldest,
                            newest_seen,
                        )
                        break
                else:
                    self.last_feed_range_reached = False
                    self.last_feed_oldest_seen = oldest_card_seen
                    self.last_feed_newest_seen = newest_seen
                    self.last_feed_collect_reason = stop_reason
                    self.last_feed_collected_urls = len(collected)
                    self.last_feed_rounds = rounds
                    self.last_feed_stable_rounds = stable_rounds
                    self._logger.info(
                        "feed url collect stop: stable cards for too long collected=%s cards=%s stable_rounds=%s rounds=%s",
                        len(collected),
                        card_count,
                        stable_rounds,
                        rounds,
                    )
                    break

            rounds += 1
            scroll = self._scroll_feed_down(page)
            if rounds % 20 == 0:
                try:
                    self._logger.info(
                        "feed scroll diag: chosen=%s moved=%s top=%s/%s client=%s",
                        scroll.get("chosen"),
                        scroll.get("moved"),
                        scroll.get("top"),
                        scroll.get("height"),
                        scroll.get("client"),
                    )
                except Exception:  # noqa: BLE001
                    pass

            # Detect 'no growth' (neither cards nor collected URLs increase) and try kick scrolling.
            if len(collected) <= prev_progress_size and card_count <= prev_progress_cards:
                no_growth_rounds += 1
            else:
                no_growth_rounds = 0
            prev_progress_size = len(collected)
            prev_progress_cards = card_count

            if until_range and no_growth_rounds in {12, 24, 36}:
                kick = self._kick_scroll(page)
                self._logger.info(
                    "feed kick scroll: no_growth_rounds=%s moved=%s before=%s after=%s height=%s client=%s collected=%s cards=%s",
                    no_growth_rounds,
                    kick.get("moved"),
                    kick.get("before"),
                    kick.get("after"),
                    kick.get("height"),
                    kick.get("client"),
                    len(collected),
                    card_count,
                )
                page.wait_for_timeout(1200)

            if until_range and no_growth_rounds >= 48 and time.time() - started_at > min(90.0, time_budget * 0.25):
                stop_reason = "stalled_no_growth"
                reached, oldest = _diagnose_range_reached(page, collected, self._locate_post_elements(page))
                self.last_feed_range_reached = reached
                self.last_feed_oldest_seen = oldest
                self.last_feed_newest_seen = newest_seen
                self.last_feed_collect_reason = stop_reason
                self.last_feed_collected_urls = len(collected)
                self.last_feed_rounds = rounds
                self.last_feed_stable_rounds = stable_rounds
                self._logger.info(
                    "feed url collect stop: stalled no growth collected=%s cards=%s rounds=%s stable=%s range_reached=%s oldest_seen=%s newest_seen=%s",
                    len(collected),
                    card_count,
                    rounds,
                    stable_rounds,
                    reached,
                    oldest,
                    newest_seen,
                )
                break
            page.wait_for_timeout(800 if until_range else 550)

        if not stop_reason:
            if len(collected) >= limit:
                stop_reason = "limit"
            elif rounds >= max_rounds:
                stop_reason = "max_rounds"
            else:
                stop_reason = "unknown"
        # Final snapshot (if not already populated by an earlier stop).
        if self.last_feed_collect_reason != stop_reason or self.last_feed_collected_urls != len(collected):
            reached, oldest = (False, oldest_card_seen)
            if until_range and stop_reason not in {"range_reached"}:
                reached, oldest = _diagnose_range_reached(page, collected, self._locate_post_elements(page))
            self.last_feed_range_reached = reached
            self.last_feed_oldest_seen = oldest
            self.last_feed_newest_seen = newest_seen
            self.last_feed_collect_reason = stop_reason
            self.last_feed_collected_urls = len(collected)
            self.last_feed_rounds = rounds
            self.last_feed_stable_rounds = stable_rounds
            self._logger.info(
                "feed url collect summary: reason=%s collected=%s rounds=%s stable=%s range_reached=%s oldest_seen=%s newest_seen=%s",
                stop_reason,
                len(collected),
                rounds,
                stable_rounds,
                reached,
                oldest,
                newest_seen,
            )

        return collected

    def _peek_post_created_at(self, page, url: str) -> datetime | None:
        detail_page = page.context.new_page()
        try:
            self._goto(detail_page, url)
            self._wait_for_detail_ready(detail_page)
            root = detail_page.locator("body")
            created_text = self._extract_post_created_text(root)
            return self._parse_absolute_datetime_or_none(created_text)
        except Exception:  # noqa: BLE001
            return None
        finally:
            detail_page.close()

    def _parse_absolute_datetime_or_none(self, value: str) -> datetime | None:
        if not (value or "").strip():
            return None
        value = value.strip()
        if self._is_relative_band_time(value):
            return None
        for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
            try:
                return datetime.strptime(value, fmt)
            except ValueError:
                continue
        return BrowserAutomationClient._parse_korean_datetime(value)

    def _created_before_range_start(self, created_at: datetime) -> bool:
        if not self.collect_until_range or self.range_start_date is None:
            return False
        tz = ZoneInfo(self.timezone_str)
        start_dt = datetime.combine(self.range_start_date, timeofday.min).replace(tzinfo=tz)
        ca = created_at
        if ca.tzinfo is None:
            ca = ca.replace(tzinfo=tz)
        else:
            ca = ca.astimezone(tz)
        return ca < start_dt

    def _build_post_from_detail_page(self, page, post_url: str, band_id: str, index: int) -> Post:
        detail_page = page.context.new_page()
        try:
            self._goto(detail_page, post_url)

            # Guard: ensure we actually landed on the requested post detail page.
            # Deleted/private posts can redirect to the band feed (latest post), which would
            # incorrectly attach newest content to the missing post_id.
            # Wait briefly for SPA URL settle before treating temporary feed URL as failure.
            expected_match = re.search(r"/band/(\d+)/post/(\d+)", urlparse(post_url).path)
            expected_post_id = expected_match.group(2) if expected_match else ""
            landed = self._wait_for_detail_url(detail_page, band_id=band_id, expected_post_id=expected_post_id)
            landed_match = re.search(r"/band/(\d+)/post/(\d+)", urlparse(landed).path)
            if not landed_match or landed_match.group(1) != band_id:
                raise RuntimeError(f"post detail redirect/mismatch: expected band={band_id} url={post_url} landed={landed}")
            if expected_post_id and landed_match.group(2) != expected_post_id:
                raise RuntimeError(
                    f"post detail redirect/mismatch: expected post={expected_post_id} url={post_url} landed={landed}"
                )
            if re.search(r"/band/\d+/post/?$", urlparse(landed).path.rstrip("/")):
                raise RuntimeError(f"post detail redirect to feed: expected post={expected_post_id} landed={landed}")

            self._wait_for_detail_ready(detail_page)
            root = detail_page.locator("body")
            post_id_match = re.search(r"/post/(\d+)", post_url)
            post_id = post_id_match.group(1) if post_id_match else f"browser_{index}"
            title = self._first_text(root, self.title_selectors)
            content = self._first_text(root, self.content_selectors)
            author = self._first_text(root, self.author_selectors)
            created_text = self._extract_post_created_text(root)
            created_at = self._parse_datetime(created_text)

            attachments = []
            image_nodes = root.locator(
                ".postBody a[href] img, .postText a[href] img, .postAdded a[href] img, .postBody img[src], .postText img[src], .postAdded img[src]"
            )
            for img_idx in range(image_nodes.count()):
                src = self._pick_original_image_url(image_nodes.nth(img_idx))
                if src:
                    attachments.append(
                        Attachment(
                            attachment_id=f"{post_id}_{img_idx+1}",
                            attachment_type="image",
                            source_url=src,
                        )
                    )

            self._expand_comment_area(root)
            comments, dropped_count, _ = self._extract_comments(root, post_id)
            if not comments:
                comments = self._extract_comment_bodies(root, post_id)
            status = "partial" if dropped_count > 0 else "ok"
            return Post(
                post_id=post_id,
                band_id=band_id,
                author_name=author,
                author_key="",
                title=title,
                content=content,
                created_at=created_at,
                post_url=post_url,
                collect_status=status,
                attachments=attachments,
                comments=comments,
            )
        finally:
            detail_page.close()

    def _ensure_post_cards_loaded(self, page, target_count: int, max_scrolls: int = 80) -> bool:
        if target_count <= 0:
            return True
        # First wait for SPA to render at least one card before scrolling.
        if not self._wait_for_post_cards(page, min_count=1):
            return False
        if self._locate_post_elements(page).count() >= target_count:
            return True
        stable_rounds = 0
        prev_count = -1
        scrolls = 0
        while scrolls <= max_scrolls:
            count = self._locate_post_elements(page).count()
            if count >= target_count:
                return True
            self._scroll_feed_down(page)
            page.wait_for_timeout(550)
            scrolls += 1
            new_count = self._locate_post_elements(page).count()
            if new_count <= prev_count:
                stable_rounds += 1
            else:
                stable_rounds = 0
            prev_count = new_count
            if stable_rounds >= 12:
                break
        return self._locate_post_elements(page).count() >= target_count

    def _scroll_feed_down(self, page) -> dict[str, object]:
        """Scroll the feed down and return scroll metrics (best-effort).

        BAND often uses nested scroll containers; blindly scrolling window can fail.
        We try to detect a scrollable container that actually changes scrollTop and
        drive that element. Returned metrics help diagnose 'scroll but no new cards'.
        """

        return page.evaluate(
            """
            () => {
              const delta = 4500;
              const clampAdd = (val, add, maxVal) => Math.min(val + add, Math.max(val + add, maxVal));

              const labelEl = (el) => {
                if (!el) return "none";
                const tag = (el.tagName || "").toLowerCase();
                const id = el.id ? `#${el.id}` : "";
                const cls = (el.className && typeof el.className === "string")
                  ? "." + el.className.trim().split(/\\s+/).slice(0, 4).join(".")
                  : "";
                return `${tag}${id}${cls}`.slice(0, 120);
              };

              const canScroll = (el) => {
                if (!el) return false;
                const ch = el.clientHeight || 0;
                const sh = el.scrollHeight || 0;
                if (ch < 120) return false;
                return (sh - ch) > 200;
              };

              const attemptScroll = (el) => {
                if (!el) return { ok: false, before: 0, after: 0 };
                const before = el.scrollTop || 0;
                el.scrollTop = Math.min(before + delta, (el.scrollHeight || 0));
                const after = el.scrollTop || 0;
                return { ok: after > before, before, after };
              };

              // Candidate list: known wrappers + document scroller + largest scrollable.
              const candidates = [];
              const known = [
                document.scrollingElement,
                document.documentElement,
                document.body,
                document.querySelector("main"),
                document.querySelector("#content"),
                document.querySelector(".content"),
                document.querySelector(".uViewport"),
                document.querySelector(".uScroll"),
                document.querySelector(".uScroller"),
                document.querySelector(".postList"),
                document.querySelector(".list"),
              ].filter(Boolean);
              for (const el of known) candidates.push(el);

              // Add a few biggest scrollables to improve hit rate without scanning everything.
              const all = Array.from(document.querySelectorAll("main, section, div, ul, ol"))
                .filter(canScroll)
                .sort((a, b) => (b.scrollHeight - b.clientHeight) - (a.scrollHeight - a.clientHeight))
                .slice(0, 6);
              for (const el of all) candidates.push(el);

              // Try window scroll too (some pages bind to it).
              window.scrollBy(0, delta);

              let chosen = null;
              let chosenAttempt = null;
              for (const el of candidates) {
                if (!canScroll(el)) continue;
                const attempt = attemptScroll(el);
                if (attempt.ok) {
                  chosen = el;
                  chosenAttempt = attempt;
                  break;
                }
              }

              const el = chosen || document.scrollingElement || document.documentElement || document.body;
              const top = el ? (el.scrollTop || 0) : 0;
              const height = el ? (el.scrollHeight || 0) : 0;
              const client = el ? (el.clientHeight || 0) : 0;
              const attempt = chosenAttempt || attemptScroll(el);

              return {
                chosen: labelEl(el),
                top,
                height,
                client,
                moved: !!attempt.ok,
                before: attempt.before,
                after: attempt.after,
              };
            }
            """
        )

    def _kick_scroll(self, page) -> dict[str, object]:
        """Try a 'kick' pattern: scroll up a bit, then down hard, to trigger lazy loading."""
        return page.evaluate(
            """
            () => {
              const down = 9000;
              const up = 2200;
              const canScroll = (el) => {
                if (!el) return false;
                const ch = el.clientHeight || 0;
                const sh = el.scrollHeight || 0;
                if (ch < 120) return false;
                return (sh - ch) > 200;
              };
              const attempt = (el) => {
                if (!el) return { ok: false, before: 0, after: 0 };
                const before = el.scrollTop || 0;
                el.scrollTop = Math.max(0, before - up);
                el.scrollTop = Math.min((el.scrollTop || 0) + down, (el.scrollHeight || 0));
                const after = el.scrollTop || 0;
                return { ok: after !== before, before, after };
              };
              const pick = () => {
                const known = [
                  document.scrollingElement,
                  document.documentElement,
                  document.body,
                  document.querySelector("main"),
                  document.querySelector("#content"),
                  document.querySelector(".content"),
                  document.querySelector(".uViewport"),
                  document.querySelector(".uScroll"),
                  document.querySelector(".uScroller"),
                ].filter(Boolean);
                for (const el of known) if (canScroll(el)) return el;
                const all = Array.from(document.querySelectorAll("main, section, div, ul, ol"))
                  .filter(canScroll)
                  .sort((a, b) => (b.scrollHeight - b.clientHeight) - (a.scrollHeight - a.clientHeight))[0];
                return all || document.scrollingElement || document.documentElement || document.body;
              };
              const el = pick();
              const r = attempt(el);
              return {
                moved: !!r.ok,
                before: r.before,
                after: r.after,
                height: el ? (el.scrollHeight || 0) : 0,
                client: el ? (el.clientHeight || 0) : 0,
              };
            }
            """
        )

    def _manual_assist_collect(self, page, band_id: str, existing_ids: set[str]) -> list[Post]:
        deadline = time.time() + self.manual_assist_seconds
        collected: list[Post] = []
        page.bring_to_front()
        while time.time() < deadline:
            modal = self._locate_modal_scope(page)
            if modal is not None:
                try:
                    post = self._build_post_from_scope(modal, band_id, int(time.time()), "manual", page)
                    if post.post_id not in existing_ids:
                        existing_ids.add(post.post_id)
                        collected.append(post)
                except Exception:  # noqa: BLE001
                    pass
            page.wait_for_timeout(700)
        return collected

    def _open_post_modal(self, card, page) -> None:
        clicked = False
        for selector in self.post_click_selectors:
            loc = card.locator(selector)
            if loc.count() > 0:
                loc.first.click(timeout=3000)
                clicked = True
                break
        if not clicked:
            card.click(timeout=3000)
        page.wait_for_timeout(1000)

    def _locate_modal_scope(self, page):
        for selector in self.modal_selectors:
            loc = page.locator(selector)
            if loc.count() > 0 and loc.first.is_visible():
                return loc.first
        return None

    def _close_modal(self, page) -> None:
        for selector in self.modal_close_selectors:
            close_btn = page.locator(selector)
            if close_btn.count() > 0 and close_btn.first.is_visible():
                close_btn.first.click(timeout=2000)
                page.wait_for_timeout(500)
                return
        page.keyboard.press("Escape")
        page.wait_for_timeout(300)

    def _post_header_time_root(self, scope):
        """Locator to the post author/header block only (not comment list)."""
        for sel in self.post_header_time_root_selectors:
            loc = scope.locator(sel)
            if loc.count() > 0:
                return loc.first
        return None

    @staticmethod
    def _is_time_in_comment_region(time_el) -> bool:
        """True if this time element is under a comment list / comment item (not post header)."""
        if time_el.count() == 0:
            return True
        try:
            return bool(
                time_el.evaluate(
                    """el => !!el.closest(
                        '.sCommentList, .uCommentList, [class*="commentList"], .commentBody, [data-viewname*="Comment"]'
                    )"""
                )
            )
        except Exception:  # noqa: BLE001
            return False

    def _post_time_fallback_excluding_comments(self, scope) -> str:
        """If header block is missing, use first time[title] with full Korean date that is not under comment UI."""
        all_t = scope.locator("time[title*='년']")
        n = min(all_t.count(), 30)
        for i in range(n):
            el = all_t.nth(i)
            if self._is_time_in_comment_region(el):
                continue
            title = (el.get_attribute("title") or "").strip()
            if title and self._looks_like_korean_absolute_datetime(title):
                return title
        return ""

    def _extract_post_created_text(self, scope) -> str:
        """Post header time: prefer ISO datetime, then time[title] (Korean), then non-relative visible text.

        Scans only `.postWriterInfoWrap` / header region so comment `time` is never used for `created_at`.
        If the header block is not found, falls back to the first non-comment `time[title]`.
        """
        header = self._post_header_time_root(scope)
        if header is not None:
            iso = self._first_attr(header, "datetime", self.datetime_selectors)
            if iso:
                return iso
            for sel in self.datetime_selectors:
                loc = header.locator(sel)
                n = min(loc.count(), 6)
                for j in range(n):
                    title = (loc.nth(j).get_attribute("title") or "").strip()
                    if title and self._looks_like_korean_absolute_datetime(title):
                        return title
            titled = header.locator("time[title*='년']")
            if titled.count() > 0:
                title = (titled.first.get_attribute("title") or "").strip()
                if title:
                    return title
            times = header.locator("time")
            for j in range(min(times.count(), 8)):
                title = (times.nth(j).get_attribute("title") or "").strip()
                if title and self._looks_like_korean_absolute_datetime(title):
                    return title
            vis = self._first_text(header, self.datetime_selectors)
            if vis and not self._is_relative_band_time(vis) and self._looks_like_korean_absolute_datetime(vis):
                return vis
        return self._post_time_fallback_excluding_comments(scope)

    @staticmethod
    def _looks_like_korean_absolute_datetime(text: str) -> bool:
        return "년" in text and "월" in text and ("오전" in text or "오후" in text)

    @staticmethod
    def _is_relative_band_time(text: str) -> bool:
        t = (text or "").strip()
        if not t:
            return True
        if re.search(r"\d+\s*초\s*전", t):
            return True
        if re.search(r"\d+\s*분\s*전", t):
            return True
        if re.search(r"\d+\s*시간\s*전", t):
            return True
        if re.search(r"\d+\s*일\s*전", t):
            return True
        if re.search(r"\d+\s*주\s*전", t):
            return True
        if re.search(r"\d+\s*개월\s*전", t):
            return True
        if t in {"어제", "그제", "그저께"}:
            return True
        return False

    def _build_post_from_scope(self, scope, band_id: str, index: int, status: str, page=None) -> Post:
        post_id, post_url = self._extract_post_id_and_url(scope, band_id, index)
        title = self._first_text(scope, self.title_selectors)
        content = self._first_text(scope, self.content_selectors)
        author = self._first_text(scope, self.author_selectors)
        created_text = self._extract_post_created_text(scope)
        created_at = self._parse_datetime(created_text)

        attachments = []
        image_nodes = scope.locator(
            ".postBody a[href] img, .postText a[href] img, .postAdded a[href] img, .postBody img[src], .postText img[src], .postAdded img[src]"
        )
        for img_idx in range(image_nodes.count()):
            src = self._pick_original_image_url(image_nodes.nth(img_idx))
            if src:
                attachments.append(
                    Attachment(
                        attachment_id=f"{post_id}_{img_idx+1}",
                        attachment_type="image",
                        source_url=src,
                    )
                )
        self._expand_comment_area(scope)
        comments, dropped_count, node_count = self._extract_comments(scope, post_id)
        if not comments:
            # Some BAND layouts render comment list outside the post body wrapper.
            body_scope = scope.locator("xpath=ancestor::body")
            fallback_comments, fallback_dropped, fallback_nodes = self._extract_comments(body_scope, post_id)
            if fallback_comments:
                comments = fallback_comments
                dropped_count = fallback_dropped
                node_count = fallback_nodes
        if not comments and page is not None and post_url:
            detail_comments = self._extract_comments_from_post_page(page, post_url, post_id)
            if detail_comments:
                comments = detail_comments
        self._logger.debug(
            "post comment parse stats post_id=%s nodes=%s parsed=%s dropped=%s",
            post_id,
            node_count,
            len(comments),
            dropped_count,
        )
        final_status = status
        if dropped_count > 0:
            final_status = "partial"
        return Post(
            post_id=post_id,
            band_id=band_id,
            author_name=author,
            author_key="",
            title=title,
            content=content,
            created_at=created_at,
            post_url=post_url,
            collect_status=final_status,
            attachments=attachments,
            comments=comments,
        )

    def _extract_comments_from_post_page(self, page, post_url: str, post_id: str) -> list[Comment]:
        detail_page = None
        comments: list[Comment] = []
        try:
            detail_page = page.context.new_page()
            self._goto(detail_page, post_url)
            self._wait_for_detail_ready(detail_page)
            root = detail_page.locator("body")
            self._expand_comment_area(root)
            parsed, _, _ = self._extract_comments(root, post_id)
            comments = parsed
            if not comments:
                comments = self._extract_comment_bodies(root, post_id)
        except Exception:  # noqa: BLE001
            return []
        finally:
            if detail_page is not None:
                detail_page.close()
        return comments

    def _extract_comment_bodies(self, root, post_id: str) -> list[Comment]:
        comments: list[Comment] = []
        bodies = root.locator(".commentBody")
        for idx in range(bodies.count()):
            body = bodies.nth(idx)
            container = body.locator("xpath=parent::*")
            content = self._first_text(body, ["._commentContent", ".txt", ".text", ".commentText"])
            author = self._first_text(container, [".name", ".writer", ".author"])
            created_text = self._first_attr(container, "datetime", ["time.time", "time"]) or self._first_text(
                container, ["time.time", "time", ".time"]
            )
            if self._is_non_comment_row("", author, content):
                continue
            comments.append(
                Comment(
                    comment_id=f"{post_id}_body_{idx+1}",
                    post_id=post_id,
                    parent_comment_id=None,
                    author=author,
                    content=content,
                    created_at=self._parse_datetime(created_text),
                )
            )
        return comments

    def _expand_comment_area(self, scope) -> None:
        expand_selectors = [
            "button:has-text('댓글')",
            "a:has-text('댓글')",
            ".commentToggle",
            ".btnComment",
        ]
        for selector in expand_selectors:
            loc = scope.locator(selector)
            if loc.count() > 0 and loc.first.is_visible():
                try:
                    loc.first.click(timeout=1200)
                    self._wait_for_comment_nodes(scope, timeout_seconds=1.8)
                    return
                except Exception:  # noqa: BLE001
                    continue

    def _wait_for_comment_nodes(self, scope, timeout_seconds: float = 1.5) -> None:
        end_at = time.time() + max(0.2, timeout_seconds)
        while time.time() < end_at:
            if self._find_comment_nodes(scope).count() > 0:
                return
            time.sleep(0.2)

    def _new_context(self, browser):
        if self.session_state_path and self.session_state_path.exists():
            return browser.new_context(storage_state=str(self.session_state_path))
        return browser.new_context()

    def _save_session_state(self, context) -> None:
        if not self.session_state_path:
            return
        self.session_state_path.parent.mkdir(parents=True, exist_ok=True)
        context.storage_state(path=str(self.session_state_path))

    def _goto(self, page, url: str, *, wait_until: str = "domcontentloaded"):
        return page.goto(url, wait_until=wait_until, timeout=self.navigation_timeout_ms)

    def _wait_for_post_cards(self, page, *, timeout_seconds: float | None = None, min_count: int = 1) -> bool:
        """Poll until feed post cards are present (Band SPA often needs several seconds)."""
        timeout = self.feed_ready_timeout_seconds if timeout_seconds is None else float(timeout_seconds)
        end_at = time.time() + max(0.5, timeout)
        while time.time() < end_at:
            try:
                if self._locate_post_elements(page).count() >= min_count:
                    return True
            except Exception:  # noqa: BLE001
                pass
            page.wait_for_timeout(400)
        try:
            return self._locate_post_elements(page).count() >= min_count
        except Exception:  # noqa: BLE001
            return False

    def _wait_for_detail_url(self, page, *, band_id: str, expected_post_id: str = "") -> str:
        """Wait for SPA URL to settle on the expected post detail path."""
        end_at = time.time() + self.detail_ready_timeout_seconds
        last = (page.url or "").strip()
        while time.time() < end_at:
            last = (page.url or "").strip()
            match = re.search(r"/band/(\d+)/post/(\d+)", urlparse(last).path)
            if match and match.group(1) == band_id and (not expected_post_id or match.group(2) == expected_post_id):
                return last
            # Login redirect is immediate failure.
            lower = last.lower()
            if "auth.band.us" in lower or "/login" in lower:
                return last
            page.wait_for_timeout(300)
        return last

    def _wait_for_detail_ready(self, page) -> None:
        """Wait for post detail content markers after navigation."""
        selectors = [
            ".postWriterInfoWrap",
            "[data-viewname='DPostView']",
            *list(self.content_selectors[:3]),
            *list(self.author_selectors[:2]),
        ]
        end_at = time.time() + self.detail_ready_timeout_seconds
        while time.time() < end_at:
            for selector in selectors:
                try:
                    loc = page.locator(selector)
                    if loc.count() <= 0:
                        continue
                    text = (loc.first.text_content() or "").strip()
                    if text or selector.startswith("[data-viewname"):
                        return
                except Exception:  # noqa: BLE001
                    continue
            page.wait_for_timeout(300)

    def _try_open_posts(self, page, band_id: str) -> bool:
        target_url = f"{self.base_url}/band/{band_id}/post"
        self._goto(page, target_url)
        self._assert_current_band(page, band_id, "start_url_mismatch")
        ready = self._wait_for_post_cards(page)
        if not ready:
            self._logger.warning(
                "feed ready timeout: no post cards within %ss (url=%s)",
                self.feed_ready_timeout_seconds,
                page.url,
            )
        return ready

    @staticmethod
    def _extract_band_candidates_from_page(page) -> list[str]:
        html = page.content()
        ids = re.findall(r"/band/(\d+)/post", html)
        unique_ids: list[str] = []
        seen = set()
        for item in ids:
            if item not in seen:
                seen.add(item)
                unique_ids.append(item)
        return unique_ids

    def _locate_post_elements(self, page):
        # Prefer elements that actually contain a post link. Some broad selectors like `article`
        # can match many non-post nodes (headers, placeholders) and cause url collection to stall.
        post_link = page.locator("a[href*='/post/']")
        for selector in self.post_selectors:
            locator = page.locator(selector)
            try:
                with_link = locator.filter(has=post_link)
                if with_link.count() > 0:
                    return with_link
            except Exception:  # noqa: BLE001
                # Older Playwright may not support `has` filter for some locator types.
                if locator.count() > 0:
                    return locator
        fallback = self.post_selectors[0] if self.post_selectors else "[data-viewname='DPostItemView']"
        return page.locator(fallback)

    def _login(self, page) -> None:
        page.goto(self.login_url, wait_until="domcontentloaded")
        self._open_email_login_form(page)

        email_input = page.locator(
            "input[type='email'], input[name='email'], input[name='username'], input[name='userid'], input[id*='email']"
        )
        password_input = page.locator(
            "input[type='password'], input[name='password'], input[name='passwd'], input[id*='password']"
        )
        if email_input.count() == 0:
            self._dump_page_debug(page, "login_form_not_found")
            raise RuntimeError("로그인 입력 폼을 찾지 못했습니다. 로그인 페이지 구조가 변경되었을 수 있습니다.")

        email_input.first.click()
        email_input.first.fill("")
        email_input.first.type(self.email, delay=40)
        email_input.first.press("Tab")
        page.wait_for_timeout(300)

        if password_input.count() == 0:
            # Two-step login flow: submit email first, then password appears.
            submit_btn = page.locator("button[type='submit'], input[type='submit'], button:has-text('Next'), button:has-text('다음')")
            if submit_btn.count() > 0:
                submit_btn.first.click()
            else:
                page.keyboard.press("Enter")
            page.wait_for_timeout(2500)
            password_input = page.locator(
                "input[type='password'], input[name='password'], input[name='passwd'], input[id*='password']"
            )
            if password_input.count() == 0:
                self._dump_page_debug(page, "password_form_not_found")
                raise RuntimeError("비밀번호 입력 폼을 찾지 못했습니다. 이메일 2단계 로그인 흐름을 확인하세요.")

        password_input.first.fill(self.password)
        page.click("button[type='submit'], button:has-text('로그인'), button:has-text('Login')")
        page.wait_for_timeout(2000)
        self._diagnose_login_blockers(page)

    def _open_email_login_form(self, page) -> None:
        email_login_link = page.locator("#email_login_a, a[href*='email_login'], a:has-text('Email')")
        if email_login_link.count() > 0:
            email_login_link.first.click()
            page.wait_for_timeout(1200)
            return

        # Some pages are already on email form; keep going.
        # If neither form nor link is available, diagnostics in _login will handle it.

    def _extract_comments(self, node, post_id: str) -> tuple[list[Comment], int, int]:
        comments: list[Comment] = []
        dropped_count = 0
        comment_nodes = self._find_comment_nodes(node)
        count = comment_nodes.count()
        for idx in range(count):
            c = comment_nodes.nth(idx)
            raw_comment_id = (c.get_attribute("data-comment-key") or "").strip()
            comment_id = raw_comment_id or f"{post_id}_c_{idx+1}"
            author = self._first_text(
                c,
                [
                    ".commentWriter .text",
                    ".cmtWriter .text",
                    ".writer .text",
                    ".commentWriter",
                    ".writer",
                    ".name",
                ],
            )
            content = self._first_text(
                c,
                [
                    ".txt",
                    ".txtBody",
                    ".commentText",
                    ".text",
                    ".commentBody",
                    ".comment",
                ],
            )
            if not content:
                content = " ".join((c.text_content() or "").split())
            created_text = self._first_attr(c, "datetime", ["time", ".time time"]) or self._first_text(
                c, ["time", ".time", ".date", ".created"]
            )

            if self._is_non_comment_row(raw_comment_id, author, content):
                dropped_count += 1
                continue
            parent_id = c.get_attribute("data-parent-comment-key") or None
            comments.append(
                Comment(
                    comment_id=comment_id,
                    post_id=post_id,
                    parent_comment_id=parent_id,
                    author=author,
                    content=content,
                    created_at=self._parse_datetime(created_text),
                )
            )
        return comments, dropped_count, count

    def _find_comment_nodes(self, node):
        primary = self._first_locator(node, self.comment_selectors)
        if primary.count() > 0:
            return primary

        fallback_selectors = [
            "[data-viewname*='CommentListItem']",
            "[data-viewname*='CommentList'] [data-comment-key]",
            ".commentList li",
            ".uCommentList li",
            ".sCommentList li",
            "li:has([data-comment-key])",
        ]
        for selector in fallback_selectors:
            loc = node.locator(selector)
            if loc.count() > 0:
                return loc
        return node.locator("[data-comment-key]")

    @staticmethod
    def _is_non_comment_row(comment_id: str, author: str, content: str) -> bool:
        # If platform gives a comment key, treat it as a real comment.
        if comment_id:
            return False
        if not (content or "").strip():
            return True
        text = f"{author} {content}".strip()
        if len(text) < 2:
            return True
        lowered = text.lower()
        ui_exact_tokens = {
            "댓글",
            "답글",
            "더보기",
            "좋아요",
            "공유",
            "댓글 입력",
            "답글 입력",
            "등록",
            "댓글 수정",
            "댓글 삭제",
            "주소 복사",
            "이 멤버의 댓글 차단하기",
            "신고하기",
            "comment",
            "reply",
            "like",
            "share",
        }
        return lowered in ui_exact_tokens

    @staticmethod
    def _is_band_media_html_page_url(url: str) -> bool:
        """`/band/{id}/media/{id}` 는 GET 시 HTML 뷰어 페이지인 경우가 많아 이미지 바이너리 URL로 쓰면 안 됨."""
        if not (url or "").strip():
            return False
        path = (urlparse(url).path or "").rstrip("/")
        if not re.search(r"/band/\d+/media/\d+$", path):
            return False
        if re.search(r"\.(jpe?g|png|gif|webp|bmp|avif)(?:\?|$)", path, re.I):
            return False
        return True

    @staticmethod
    def _looks_like_cdn_image_url(url: str) -> bool:
        u = (url or "").lower()
        return any(h in u for h in ("pstatic.net", "naver.net", "phinf.pstatic", "dthumb-phinf", "ssl.pstatic"))

    @staticmethod
    def _cdn_image_url_sort_key(url: str) -> tuple[int, str]:
        """정렬: CDN 후보 먼저, 그다음 기타(미디어 페이지는 _is_probable_original에서 제외)."""
        rank = 0 if BrowserAutomationClient._looks_like_cdn_image_url(url) else 1
        return (rank, url)

    def _pick_original_image_url(self, image_node) -> str:
        candidates: list[str] = []
        for attr in ("data-original", "data-src", "data-full", "src"):
            value = (image_node.get_attribute(attr) or "").strip()
            if value:
                candidates.append(value)

        parent_link = image_node.locator("xpath=ancestor::a[1]")
        if parent_link.count() > 0:
            href = (parent_link.first.get_attribute("href") or "").strip()
            if href:
                norm = self._normalize_image_url(href)
                if norm and not self._is_band_media_html_page_url(norm):
                    candidates.append(href)

        normalized: list[str] = []
        seen: set[str] = set()
        for raw in candidates:
            u = self._normalize_image_url(raw)
            if u and u not in seen:
                seen.add(u)
                normalized.append(u)

        normalized.sort(key=self._cdn_image_url_sort_key)

        for url in normalized:
            if self._is_probable_original(url):
                return url
        return normalized[0] if normalized else ""

    def _normalize_image_url(self, url: str) -> str:
        if not url:
            return ""
        if url.startswith("//"):
            url = f"https:{url}"
        elif url.startswith("/") and not url.startswith("//"):
            url = f"{self.base_url}{url}"
        # Remove common thumbnail query type variants.
        url = re.sub(r"([?&])type=[^&]+", "", url)
        url = re.sub(r"[?&]$", "", url)
        return url

    @staticmethod
    def _is_probable_original(url: str) -> bool:
        if BrowserAutomationClient._is_band_media_html_page_url(url):
            return False
        lowered = url.lower()
        thumbnail_hints = ["type=s", "type=w", "thumbnail", "thumb", "small"]
        return not any(token in lowered for token in thumbnail_hints)

    def _extract_post_id_and_url(self, node, band_id: str, index: int) -> tuple[str, str]:
        link_locator = node.locator("a[href*='/post/']")
        link = link_locator.first if link_locator.count() > 0 else None
        href = ""
        if link is not None:
            href = (link.get_attribute("href") or "").strip()
        if not href:
            post_id = node.get_attribute("data-post-key") or f"browser_{index}"
            return post_id, f"{self.base_url}/band/{band_id}/post/{post_id}"
        if href.startswith("/"):
            href = f"{self.base_url}{href}"
        parsed = urlparse(href)
        self._assert_url_band(parsed.path, band_id, href)
        match = re.search(r"/post/(\d+)", parsed.path)
        post_id = match.group(1) if match else (node.get_attribute("data-post-key") or f"browser_{index}")
        return post_id, href

    def _assert_current_band(self, page, expected_band_id: str, debug_tag: str) -> None:
        current_url = page.url
        parsed = urlparse(current_url)
        self._assert_url_band(parsed.path, expected_band_id, current_url, debug_tag=debug_tag, page=page)

    def _assert_url_band(self, path: str, expected_band_id: str, url: str, debug_tag: str = "band_mismatch", page=None) -> None:
        parsed_full = urlparse(url)
        netloc = (parsed_full.netloc or "").lower()
        url_path = (parsed_full.path or "").lower()
        if "auth.band.us" in netloc or url_path.rstrip("/").endswith("/login") or url_path.startswith("/login"):
            if page is not None:
                self._dump_page_debug(page, debug_tag)
            raise BandMismatchError(
                "로그인이 필요합니다(저장 세션 만료 또는 미로그인). "
                "먼저 `python -m src.tools.manual_login`으로 로그인 후 세션을 저장하고 다시 실행하세요. "
                f"url={url}"
            )
        match = re.search(r"/band/(\d+)(?:/post(?:/\d+)?/?|$)", path)
        if not match:
            if page is not None:
                self._dump_page_debug(page, debug_tag)
            raise BandMismatchError(
                f"대상 BAND_ID({expected_band_id}) 검증 실패: 게시글 경로를 찾지 못했습니다. url={url}"
            )
        actual_band_id = match.group(1)
        if actual_band_id != expected_band_id:
            if page is not None:
                self._dump_page_debug(page, debug_tag)
            raise BandMismatchError(
                f"대상 BAND_ID({expected_band_id})와 다른 밴드({actual_band_id})가 감지되었습니다. url={url}"
            )

    @staticmethod
    def _first_text(node, selectors: list[str]) -> str:
        for selector in selectors:
            loc = node.locator(selector)
            if loc.count() > 0:
                text = (loc.first.text_content() or "").strip()
                if text:
                    return text
        return ""

    @staticmethod
    def _first_attr(node, attr: str, selectors: list[str]) -> str:
        for selector in selectors:
            loc = node.locator(selector)
            if loc.count() > 0:
                value = (loc.first.get_attribute(attr) or "").strip()
                if value:
                    return value
        return ""

    def _first_locator(self, node, selectors: list[str]):
        for selector in selectors:
            loc = node.locator(selector)
            if loc.count() > 0:
                return loc
        return node.locator(selectors[0] if selectors else "*")

    def _dump_page_debug(self, page, tag: str) -> None:
        if not self.debug_dump_on_failure:
            return
        try:
            self.debug_dump_dir.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            file_path = self.debug_dump_dir / f"{stamp}_{tag}.html"
            file_path.write_text(page.content(), encoding="utf-8")
        except Exception:  # noqa: BLE001
            return

    def _diagnose_login_blockers(self, page) -> None:
        url = page.url.lower()
        body_text = (page.locator("body").first.text_content() or "").lower()

        has_captcha = ("captcha" in url) or ("captcha" in body_text) or ("로봇이 아닙니다" in body_text)
        has_otp = ("otp" in url) or ("2단계" in body_text) or ("인증번호" in body_text) or ("보안코드" in body_text)
        still_on_login = ("login" in url) or ("로그인" in body_text and "비밀번호" in body_text)

        if has_captcha:
            self._dump_page_debug(page, "login_blocked_captcha")
            raise RuntimeError("로그인 중 CAPTCHA가 감지되었습니다. 수동 로그인 후 세션 재사용을 권장합니다.")
        if has_otp:
            self._dump_page_debug(page, "login_blocked_otp")
            raise RuntimeError("로그인 중 2차 인증(OTP/인증번호)이 필요합니다. 수동 인증 후 세션 재사용을 권장합니다.")
        if still_on_login:
            self._dump_page_debug(page, "login_failed_still_on_login")
            raise RuntimeError("로그인 실패로 보입니다. 계정 정보 또는 로그인 폼 셀렉터를 확인하세요.")

    def _parse_relative_korean_time(self, value: str) -> datetime | None:
        """밴드 UI의 'N분 전' 등을 Asia/Seoul 기준 앵커 시각으로 환산 (기간 필터 오류 방지)."""
        tz = ZoneInfo(self.timezone_str)
        now = datetime.now(tz)
        v = (value or "").strip()

        def wall(dt: datetime) -> datetime:
            return dt.replace(tzinfo=None)

        m = re.search(r"(\d+)\s*초\s*전", v)
        if m:
            return wall(now - timedelta(seconds=int(m.group(1))))
        m = re.search(r"(\d+)\s*분\s*전", v)
        if m:
            return wall(now - timedelta(minutes=int(m.group(1))))
        m = re.search(r"(\d+)\s*시간\s*전", v)
        if m:
            return wall(now - timedelta(hours=int(m.group(1))))
        m = re.search(r"(\d+)\s*일\s*전", v)
        if m:
            return wall(now - timedelta(days=int(m.group(1))))
        m = re.search(r"(\d+)\s*주\s*전", v)
        if m:
            return wall(now - timedelta(weeks=int(m.group(1))))
        m = re.search(r"(\d+)\s*개월\s*전", v)
        if m:
            return wall(now - timedelta(days=30 * int(m.group(1))))
        if v in {"어제", "Yesterday", "yesterday"}:
            return wall(now - timedelta(days=1))
        if v in {"그제", "그저께"}:
            return wall(now - timedelta(days=2))
        return None

    def _parse_datetime(self, value: str) -> datetime:
        tz = ZoneInfo(self.timezone_str)
        if not (value or "").strip():
            return datetime.now(tz).replace(tzinfo=None)
        value = value.strip()
        if self._is_relative_band_time(value):
            rel = self._parse_relative_korean_time(value)
            if rel is not None:
                return rel
        for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
            try:
                return datetime.strptime(value, fmt)
            except ValueError:
                continue
        parsed = BrowserAutomationClient._parse_korean_datetime(value)
        if parsed is not None:
            return parsed
        return datetime.now(tz).replace(tzinfo=None)

    @staticmethod
    def _parse_korean_datetime(value: str) -> datetime | None:
        m = re.search(
            r"(?P<y>\d{4})년\s*(?P<mo>\d{1,2})월\s*(?P<d>\d{1,2})일\s*(?P<ap>오전|오후)\s*(?P<h>\d{1,2}):(?P<mi>\d{2})",
            value,
        )
        if not m:
            return None
        y, mo, d = int(m.group("y")), int(m.group("mo")), int(m.group("d"))
        h, minute = int(m.group("h")), int(m.group("mi"))
        if m.group("ap") == "오전":
            if h == 12:
                h = 0
        else:
            if h != 12:
                h += 12
        return datetime(y, mo, d, h, minute, 0)
