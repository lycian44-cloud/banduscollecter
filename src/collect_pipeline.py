from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from src.clients.band_browser import BandMismatchError
from src.collector import BandCollector
from src.config import AppConfig, get_config_warnings, load_config
from src.downloader import download_post_images
from src.exporter_excel import export_to_excel
from src.telegram_notify import (
    TelegramVerboseLogHandler,
    build_run_summary,
    notify_failure,
    notify_milestone,
    verbose_log_to_telegram_enabled,
)


@dataclass
class RunResult:
    success: bool
    report_path: Path | None = None
    error_message: str | None = None
    posts_count: int = 0
    counts: dict[str, int] | None = None


def run_collect(
    overrides: dict[str, str],
    logger: logging.Logger,
    *,
    config: AppConfig | None = None,
) -> RunResult:
    """Run the same steps as `src.main` / PyQt worker: collect, download images, export xlsx."""
    collector: BandCollector | None = None
    resolved_config: AppConfig | None = config
    tg_verbose: TelegramVerboseLogHandler | None = None
    try:
        if resolved_config is None:
            resolved_config = load_config(overrides)
        config = resolved_config
        for warning in get_config_warnings(config):
            logger.warning("config check: %s", warning)
        logger.info("browser collect mode: %s", config.browser_collect_mode)
        logger.info("session mode: %s, default run mode: %s", config.session_mode, config.default_run_mode)
        logger.info(
            "auto limits: enabled=%s avg_posts_per_day=%s FEED_COLLECT_MAX_URLS(target)=%s MAX_RECENT_POSTS(cap)=%s",
            config.auto_limits,
            config.avg_posts_per_day,
            config.feed_collect_max_urls,
            config.max_recent_posts,
        )

        if verbose_log_to_telegram_enabled():
            tg_verbose = TelegramVerboseLogHandler()
            tg_verbose.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
            logger.addHandler(tg_verbose)

        notify_milestone(
            build_run_summary(
                band_id=config.band_id,
                start_date=config.start_date,
                end_date=config.end_date,
                phase="시작",
            )
        )

        collector = BandCollector(config, logger)
        try:
            posts = collector.collect()
        except BandMismatchError as exc:
            logger.error("band id guard triggered: %s", exc)
            notify_failure(f"[Band 수집 실패] 밴드 불일치\n{exc}")
            return RunResult(success=False, error_message=str(exc))
        except RuntimeError as exc:
            logger.error("runtime guard triggered: %s", exc)
            notify_failure(f"[Band 수집 실패] 실행 조건\n{exc}")
            return RunResult(success=False, error_message=str(exc))

        notify_milestone(
            build_run_summary(
                band_id=config.band_id,
                start_date=config.start_date,
                end_date=config.end_date,
                phase="게시 수집·필터 완료",
                extra=f"포함 게시글 {len(posts)}건",
            )
        )

        diag = collector.feed_collect_diagnostics()
        if diag.get("reason"):
            logger.info(
                "feed collect diag: reason=%s range_reached=%s oldest_seen=%s newest_seen=%s collected_urls=%s rounds=%s stable_rounds=%s",
                diag.get("reason"),
                diag.get("range_reached"),
                diag.get("oldest_seen"),
                diag.get("newest_seen"),
                diag.get("collected_urls"),
                diag.get("rounds"),
                diag.get("stable_rounds"),
            )
            if diag.get("gap_probe_tried"):
                logger.info(
                    "gap probe diag: tried=%s added=%s in_range=%s not_found=%s blocked=%s",
                    diag.get("gap_probe_tried"),
                    diag.get("gap_probe_added_posts"),
                    diag.get("gap_probe_in_range"),
                    diag.get("gap_probe_not_found"),
                    diag.get("gap_probe_blocked"),
                )
            if diag.get("post_id_decrement_tried"):
                logger.info(
                    "post_id decrement diag: reason=%s start_id=%s tried=%s success=%s in_range=%s not_found=%s blocked=%s consecutive_fail=%s",
                    diag.get("post_id_decrement_reason"),
                    diag.get("post_id_decrement_start_id"),
                    diag.get("post_id_decrement_tried"),
                    diag.get("post_id_decrement_success"),
                    diag.get("post_id_decrement_in_range"),
                    diag.get("post_id_decrement_not_found"),
                    diag.get("post_id_decrement_blocked"),
                    diag.get("post_id_decrement_consecutive_fail"),
                )
            if config.collect_until_range and not diag.get("range_reached"):
                logger.warning(
                    "feed collect diag: 기간 시작일 도달이 확인되지 않았습니다. 누락이 의심되면 FEED_COLLECT_TIME_BUDGET_SECONDS/FEED_COLLECT_MAX_ROUNDS 증가 또는 모달 모드 재시도를 권장합니다."
                )

        download_post_images(
            posts,
            config.image_dir,
            session_state_path=config.session_state_path,
            base_url=config.base_url,
            logger=logger,
            playwright_context_request=collector.playwright_request_api(),
        )

        notify_milestone(
            build_run_summary(
                band_id=config.band_id,
                start_date=config.start_date,
                end_date=config.end_date,
                phase="이미지 다운로드 완료",
            )
        )

        filename = f"report_{config.start_date.strftime('%Y%m%d')}_{config.end_date.strftime('%Y%m%d')}.xlsx"
        output_path = config.output_dir / filename
        try:
            counts = export_to_excel(posts, output_path)
        except PermissionError:
            stamped = datetime.now().strftime("%H%M%S")
            output_path = config.output_dir / (
                f"report_{config.start_date.strftime('%Y%m%d')}_{config.end_date.strftime('%Y%m%d')}_{stamped}.xlsx"
            )
            counts = export_to_excel(posts, output_path)

        logger.info("done. report: %s", output_path)
        logger.info("posts=%s", len(posts))
        logger.info(
            "rows posts=%s comments=%s attachments=%s",
            counts["posts"],
            counts["comments"],
            counts["attachments"],
        )
        if config.session_mode != "keep_playwright_open":
            collector.shutdown_browser()

        notify_milestone(
            build_run_summary(
                band_id=config.band_id,
                start_date=config.start_date,
                end_date=config.end_date,
                phase="완료",
                extra=(
                    f"엑셀 행: 게시 {counts['posts']} · 댓글 {counts['comments']} · 첨부 {counts['attachments']}\n"
                    f"{output_path}"
                ),
            )
        )

        return RunResult(
            success=True,
            report_path=output_path,
            posts_count=len(posts),
            counts=dict(counts),
        )
    except Exception as exc:  # noqa: BLE001
        notify_failure(f"[Band 수집 실패] 예외\n{exc}")
        return RunResult(success=False, error_message=f"실행 오류: {exc}")
    finally:
        if tg_verbose is not None:
            try:
                logger.removeHandler(tg_verbose)
            except ValueError:
                pass
        if (
            collector is not None
            and resolved_config is not None
            and resolved_config.session_mode != "keep_playwright_open"
        ):
            try:
                collector.shutdown_browser()
            except Exception:  # noqa: BLE001
                pass
