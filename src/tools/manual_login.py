from __future__ import annotations

import threading

from dotenv import load_dotenv

from src.config import load_config
from src.session_login import run_login_session_interactive


def manual_login() -> None:
    load_dotenv()
    config = load_config()

    print("브라우저를 엽니다. 직접 로그인 후 게시글 화면까지 이동하세요.")
    print("완료되면 이 터미널에서 Enter를 누르면 세션을 저장합니다.")

    save_event = threading.Event()
    cancel_event = threading.Event()

    def on_log(msg: str) -> None:
        print(msg)

    worker = threading.Thread(
        target=run_login_session_interactive,
        args=(config, on_log, save_event, cancel_event),
        kwargs={"keep_browser_open_after_save": True},
        daemon=False,
        name="manual_login_playwright",
    )
    worker.start()

    input("로그인/인증/밴드 접근이 끝났으면 Enter를 누르세요...")
    save_event.set()
    worker.join()


if __name__ == "__main__":
    manual_login()
