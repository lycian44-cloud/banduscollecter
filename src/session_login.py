from __future__ import annotations

import threading
import time
from collections.abc import Callable

from playwright.sync_api import sync_playwright

from src.config import AppConfig


def run_login_session_interactive(
    config: AppConfig,
    on_log: Callable[[str], None],
    save_event: threading.Event,
    cancel_event: threading.Event,
    *,
    keep_browser_open_after_save: bool = False,
    detach_playwright_after_save: bool = False,
) -> bool:
    """Playwright는 이 함수가 실행되는 스레드에서만 호출해야 합니다.

    - 웹 대시보드: ``detach_playwright_after_save=True`` — 세션 저장 후 **브라우저 창을 닫지
      않고** 워커만 종료합니다(수집 실행 등과 병행 가능). Playwright 드라이버는 끊지 않고
      남겨 두므로, 같은 PC에서 로그인 창을 여러 번 열면 Chromium 프로세스가 누적될 수
      있습니다. 필요 없으면 창을 직접 닫으면 됩니다.
    - CLI ``manual_login``: ``keep_browser_open_after_save=True``,
      ``detach_playwright_after_save=False`` — 저장 후 사용자가 탭을 닫을 때까지 대기한 뒤
      브라우저를 정리합니다.

    Returns:
        True if storage_state was written; False if cancelled without save.
    """
    if detach_playwright_after_save and keep_browser_open_after_save:
        raise ValueError("detach_playwright_after_save와 keep_browser_open_after_save는 동시에 True일 수 없습니다.")

    playwright = sync_playwright().start()
    browser = None
    context = None
    detach = False
    outcome = False
    try:
        browser_launcher = getattr(playwright, config.browser, playwright.chromium)
        browser = browser_launcher.launch(headless=False, slow_mo=50)
        context = browser.new_context()
        page = context.new_page()
        page.goto(config.login_url, wait_until="domcontentloaded")
        page.bring_to_front()
        try:
            page.goto(f"{config.base_url}/band/{config.band_id}/post", wait_until="domcontentloaded")
        except Exception:  # noqa: BLE001
            pass
        on_log("브라우저가 열렸습니다. 로그인·밴드 게시 화면까지 진행한 뒤, 안내에 따라 세션을 저장하세요.")

        while True:
            if cancel_event.is_set():
                on_log("취소되었습니다. 세션을 저장하지 않고 브라우저를 닫습니다.")
                outcome = False
                break
            if save_event.is_set():
                config.session_state_path.parent.mkdir(parents=True, exist_ok=True)
                context.storage_state(path=str(config.session_state_path))
                on_log(f"세션 저장 완료: {config.session_state_path}")
                if detach_playwright_after_save:
                    detach = True
                    on_log("로그인 브라우저 창은 그대로 둡니다. 필요 없을 때 직접 닫으세요.")
                    outcome = True
                    break
                if keep_browser_open_after_save:
                    on_log("브라우저를 유지합니다. 창을 닫으면 종료됩니다.")
                    try:
                        page.wait_for_event("close")
                    except Exception:  # noqa: BLE001
                        pass
                outcome = True
                break
            time.sleep(0.2)
    finally:
        if not detach:
            if context is not None:
                try:
                    context.close()
                except Exception:  # noqa: BLE001
                    pass
            if browser is not None:
                try:
                    browser.close()
                except Exception:  # noqa: BLE001
                    pass
            try:
                playwright.stop()
            except Exception:  # noqa: BLE001
                pass
    return outcome
