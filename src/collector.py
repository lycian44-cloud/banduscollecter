from __future__ import annotations

import logging

from src.clients.band_api import BandAPIClient
from src.clients.band_browser import BandMismatchError, BrowserAutomationClient
from src.config import AppConfig
from src.filtering import apply_post_filters
from src.models import Post


class BandCollector:
    def __init__(self, config: AppConfig, logger: logging.Logger) -> None:
        self.config = config
        self.logger = logger
        self.api_client = BandAPIClient(
            config.access_token,
            retry_count=config.request_retry_count,
            backoff_seconds=config.request_backoff_seconds,
            request_delay_seconds=config.request_delay_seconds,
        )
        self.browser_client = BrowserAutomationClient(
            email=config.email,
            password=config.password,
            login_url=config.login_url,
            base_url=config.base_url,
            browser_name=config.browser,
            headless=config.browser_headless,
            session_state_path=config.session_state_path,
            request_delay_seconds=config.request_delay_seconds,
            debug_dump_on_failure=config.debug_dump_on_failure,
            debug_dump_dir=config.debug_dump_dir,
            post_selectors=config.post_selectors,
            title_selectors=config.title_selectors,
            content_selectors=config.content_selectors,
            author_selectors=config.author_selectors,
            datetime_selectors=config.datetime_selectors,
            comment_selectors=config.comment_selectors,
            collect_mode=config.browser_collect_mode,
            modal_selectors=config.modal_selectors,
            modal_close_selectors=config.modal_close_selectors,
            post_click_selectors=config.post_click_selectors,
            modal_max_posts=config.modal_max_posts,
            collect_until_range=config.collect_until_range,
            range_start_date=config.start_date,
            range_end_date=config.end_date,
            timezone_str=config.timezone,
            feed_collect_max_urls=config.feed_collect_max_urls,
            max_recent_posts=config.max_recent_posts,
            feed_collect_max_rounds=config.feed_collect_max_rounds,
            feed_collect_time_budget_seconds=config.feed_collect_time_budget_seconds,
            hybrid_failure_threshold=config.hybrid_failure_threshold,
            manual_assist_seconds=config.manual_assist_seconds,
            session_mode=config.session_mode,
            default_run_mode=config.default_run_mode,
            logger=logger,
            post_id_decrement_collect=config.post_id_decrement_collect,
            post_id_decrement_max_attempts=config.post_id_decrement_max_attempts,
            post_id_decrement_consecutive_fail=config.post_id_decrement_consecutive_fail,
            post_id_decrement_time_budget_seconds=config.post_id_decrement_time_budget_seconds,
        )

    def playwright_request_api(self):
        """브라우저 수집 직후 동일 세션으로 이미지 URL 등을 요청할 때 사용."""
        return self.browser_client.active_request_api()

    def feed_collect_diagnostics(self) -> dict[str, object]:
        """브라우저 피드 URL 수집(가드/관측) 결과 요약."""
        bc = self.browser_client
        return {
            "reason": bc.last_feed_collect_reason,
            "range_reached": bc.last_feed_range_reached,
            "oldest_seen": bc.last_feed_oldest_seen,
            "newest_seen": bc.last_feed_newest_seen,
            "collected_urls": bc.last_feed_collected_urls,
            "rounds": bc.last_feed_rounds,
            "stable_rounds": bc.last_feed_stable_rounds,
            "gap_probe_added_posts": bc.last_gap_probe_added_posts,
            "gap_probe_tried": bc.last_gap_probe_tried,
            "gap_probe_in_range": bc.last_gap_probe_in_range,
            "gap_probe_not_found": bc.last_gap_probe_not_found,
            "gap_probe_blocked": bc.last_gap_probe_blocked,
            "post_id_decrement_reason": bc.last_post_id_decrement_reason,
            "post_id_decrement_start_id": bc.last_post_id_decrement_start_id,
            "post_id_decrement_tried": bc.last_post_id_decrement_tried,
            "post_id_decrement_success": bc.last_post_id_decrement_success,
            "post_id_decrement_in_range": bc.last_post_id_decrement_in_range,
            "post_id_decrement_not_found": bc.last_post_id_decrement_not_found,
            "post_id_decrement_blocked": bc.last_post_id_decrement_blocked,
            "post_id_decrement_consecutive_fail": bc.last_post_id_decrement_consecutive_fail,
        }

    def collect(self) -> list[Post]:
        raw_posts = self._collect_raw_posts()
        self.logger.info("raw posts collected: %s", len(raw_posts))

        filtered = apply_post_filters(
            posts=raw_posts,
            start_date=self.config.start_date,
            end_date=self.config.end_date,
            timezone=self.config.timezone,
            authors=self.config.authors,
            author_match_mode=self.config.author_match_mode,
            keywords=self.config.keywords,
        )
        self.logger.info("filtered posts: %s", len(filtered))
        return filtered

    def _collect_raw_posts(self) -> list[Post]:
        if self.api_client.available():
            try:
                self.logger.info("trying official Band API")
                posts = self.api_client.fetch_posts(self.config.band_id)
                if posts:
                    self.logger.info("API collection succeeded")
                    return posts
            except Exception as exc:  # noqa: BLE001
                self.logger.warning("API path failed: %s", exc)

        if self.browser_client.available():
            try:
                self.logger.info("trying browser automation fallback")
                posts = self.browser_client.fetch_posts(self.config.band_id)
                if posts:
                    self.logger.info("browser collection succeeded")
                    return posts
            except BandMismatchError as exc:
                self.logger.warning("browser path failed: %s", exc)
                raise
            except Exception as exc:  # noqa: BLE001
                self.logger.warning("browser path failed: %s", exc)

        self.logger.warning("no collection path succeeded")
        return []

    def shutdown_browser(self) -> None:
        self.browser_client.shutdown()
