from __future__ import annotations

import asyncio
import json
import logging
import os
import queue
import secrets
import threading
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from src.collect_pipeline import run_collect
from src.config import load_config
from src.env_merge import apply_updates_to_environ, default_dotenv_path, merge_env_file
from src.main import setup_logger
from src.minigames.leaderboard import HybridScoreStore, LeaderboardService, validate_game_id
from src.qna.board import HybridBoardStore, QnaService
from src.session_login import run_login_session_interactive
from src.telegram_notify import send_telegram_with_credentials

_static = Path(__file__).resolve().parent / "static"

_subscribers: list[queue.Queue[str]] = []
_sub_lock = threading.Lock()
_state_lock = threading.Lock()
_active = False
_login_running = False
_login_save_event: threading.Event | None = None
_login_cancel_event: threading.Event | None = None
_downloads: dict[str, Path] = {}


def _broadcast_event(payload: dict[str, Any]) -> None:
    line = json.dumps(payload, ensure_ascii=False)
    with _sub_lock:
        for q in _subscribers:
            try:
                q.put_nowait(line)
            except queue.Full:
                pass


class _BroadcastHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))

    def emit(self, record: logging.LogRecord) -> None:
        _broadcast_event({"type": "log", "line": self.format(record)})


def _require_dashboard_auth(request: Request) -> None:
    secret = (os.getenv("DASHBOARD_SECRET") or "").strip()
    if secret:
        auth = request.headers.get("Authorization", "")
        if auth != f"Bearer {secret}":
            raise HTTPException(401, "Unauthorized")

def _dashboard_allow_env_write() -> bool:
    """대시보드에서 .env를 수정하는 기능은 기본 OFF(배포 안전)."""
    return (os.getenv("DASHBOARD_ALLOW_ENV_WRITE") or "").strip().lower() in {"1", "true", "yes", "y", "on"}


def _run_job(overrides: dict[str, str]) -> None:
    global _active
    try:
        config = load_config(overrides)
        logger = setup_logger(config.output_dir / "run_log.txt")
        broadcast = _BroadcastHandler()
        logger.addHandler(broadcast)
        try:
            result = run_collect(overrides, logger, config=config)
        finally:
            logger.removeHandler(broadcast)

        if result.success and result.report_path:
            token = secrets.token_urlsafe(24)
            _downloads[token] = result.report_path.resolve()
            _broadcast_event(
                {
                    "type": "done",
                    "report": str(result.report_path),
                    "download_token": token,
                    "posts": result.posts_count,
                    "counts": result.counts or {},
                }
            )
        else:
            _broadcast_event({"type": "error", "message": result.error_message or "failed"})
    finally:
        with _state_lock:
            _active = False


def _login_worker(overrides: dict[str, str], save_ev: threading.Event, cancel_ev: threading.Event) -> None:
    global _login_running
    try:
        config = load_config(overrides)

        def on_log(msg: str) -> None:
            _broadcast_event({"type": "login_log", "line": msg})

        saved = run_login_session_interactive(
            config,
            on_log,
            save_ev,
            cancel_ev,
            detach_playwright_after_save=True,
        )
        if saved:
            _broadcast_event({"type": "login_status", "phase": "saved"})
        else:
            _broadcast_event({"type": "login_status", "phase": "cancelled"})
    except Exception as exc:  # noqa: BLE001
        _broadcast_event({"type": "login_status", "phase": "error", "message": str(exc)})
    finally:
        with _state_lock:
            _login_running = False


def create_app() -> FastAPI:
    app = FastAPI(title="Band 수집 대시보드", docs_url="/docs", redoc_url=None)

    @app.middleware("http")
    async def _mark_dashboard(request: Request, call_next):  # noqa: ANN001
        response = await call_next(request)
        response.headers["X-Bandus-Dashboard"] = "1"
        return response

    @app.get("/api/health")
    @app.get("/api/health/")
    async def health() -> dict[str, Any]:
        return {"ok": True, "service": "bandus-dashboard", "login_routes": True}

    leaderboard = LeaderboardService(HybridScoreStore())

    @app.get("/api/minigames/scores/{game_id}")
    @app.get("/api/minigames/scores/{game_id}/")
    async def minigame_scores(game_id: str) -> dict[str, Any]:
        try:
            gid = validate_game_id(game_id)
            scores = await asyncio.to_thread(leaderboard.top, gid)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(502, f"리더보드를 불러오지 못했습니다: {exc}") from exc
        return {"ok": True, "game": gid, "scores": scores}

    @app.post("/api/minigames/scores")
    @app.post("/api/minigames/scores/")
    async def minigame_submit(request: Request) -> dict[str, Any]:
        body = await request.json()
        if not isinstance(body, dict):
            raise HTTPException(400, "JSON object required")
        try:
            result = await asyncio.to_thread(
                leaderboard.submit,
                str(body.get("game") or ""),
                str(body.get("name") or ""),
                body.get("score"),
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(502, f"점수를 저장하지 못했습니다: {exc}") from exc
        return result

    qna = QnaService(HybridBoardStore())

    @app.get("/api/qna")
    @app.get("/api/qna/")
    async def qna_list() -> dict[str, Any]:
        try:
            posts = await asyncio.to_thread(qna.list_posts)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(502, f"QnA 게시판을 불러오지 못했습니다: {exc}") from exc
        return {"ok": True, "posts": posts}

    @app.post("/api/qna")
    @app.post("/api/qna/")
    async def qna_create(request: Request) -> dict[str, Any]:
        body = await request.json()
        if not isinstance(body, dict):
            raise HTTPException(400, "JSON object required")
        try:
            result = await asyncio.to_thread(
                qna.create_post,
                str(body.get("name") or ""),
                str(body.get("title") or ""),
                str(body.get("body") or ""),
                str(body.get("password") or ""),
                private=bool(body.get("private")),
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(502, f"질문을 저장하지 못했습니다: {exc}") from exc
        return result

    @app.post("/api/qna/{post_id}/answers")
    @app.post("/api/qna/{post_id}/answers/")
    async def qna_answer(post_id: str, request: Request) -> dict[str, Any]:
        body = await request.json()
        if not isinstance(body, dict):
            raise HTTPException(400, "JSON object required")
        try:
            result = await asyncio.to_thread(
                qna.add_answer,
                post_id,
                str(body.get("name") or ""),
                str(body.get("body") or ""),
                str(body.get("password") or ""),
                private=bool(body.get("private")),
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(502, f"답글을 저장하지 못했습니다: {exc}") from exc
        return result

    async def _qna_body(request: Request) -> dict[str, Any]:
        body = await request.json()
        if not isinstance(body, dict):
            raise HTTPException(400, "JSON object required")
        return body

    @app.post("/api/qna/{post_id}/unlock")
    async def qna_unlock(post_id: str, request: Request) -> dict[str, Any]:
        body = await _qna_body(request)
        try:
            return await asyncio.to_thread(qna.unlock_post, post_id, str(body.get("password") or ""))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(502, f"비밀글을 열지 못했습니다: {exc}") from exc

    @app.post("/api/qna/{post_id}/update")
    async def qna_update(post_id: str, request: Request) -> dict[str, Any]:
        body = await _qna_body(request)
        try:
            return await asyncio.to_thread(
                qna.update_post,
                post_id,
                str(body.get("password") or ""),
                str(body.get("title") or ""),
                str(body.get("body") or ""),
                private=bool(body.get("private")),
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(502, f"게시글을 수정하지 못했습니다: {exc}") from exc

    @app.post("/api/qna/{post_id}/delete")
    async def qna_delete(post_id: str, request: Request) -> dict[str, Any]:
        body = await _qna_body(request)
        try:
            return await asyncio.to_thread(qna.delete_post, post_id, str(body.get("password") or ""))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(502, f"게시글을 삭제하지 못했습니다: {exc}") from exc

    @app.post("/api/qna/{post_id}/answers/{answer_id}/unlock")
    async def qna_answer_unlock(post_id: str, answer_id: str, request: Request) -> dict[str, Any]:
        body = await _qna_body(request)
        try:
            return await asyncio.to_thread(qna.unlock_answer, post_id, answer_id, str(body.get("password") or ""))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(502, f"비밀 답글을 열지 못했습니다: {exc}") from exc

    @app.post("/api/qna/{post_id}/answers/{answer_id}/update")
    async def qna_answer_update(post_id: str, answer_id: str, request: Request) -> dict[str, Any]:
        body = await _qna_body(request)
        try:
            return await asyncio.to_thread(
                qna.update_answer,
                post_id,
                answer_id,
                str(body.get("password") or ""),
                str(body.get("body") or ""),
                private=bool(body.get("private")),
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(502, f"답글을 수정하지 못했습니다: {exc}") from exc

    @app.post("/api/qna/{post_id}/answers/{answer_id}/delete")
    async def qna_answer_delete(post_id: str, answer_id: str, request: Request) -> dict[str, Any]:
        body = await _qna_body(request)
        try:
            return await asyncio.to_thread(qna.delete_answer, post_id, answer_id, str(body.get("password") or ""))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(502, f"답글을 삭제하지 못했습니다: {exc}") from exc

    @app.get("/")
    async def index() -> FileResponse:
        index_path = _static / "index.html"
        if not index_path.is_file():
            raise HTTPException(500, "dashboard index.html not found")
        return FileResponse(index_path)

    @app.get("/api/stream")
    @app.get("/api/stream/")
    async def stream() -> StreamingResponse:
        q: queue.Queue[str] = queue.Queue(maxsize=8000)

        with _sub_lock:
            _subscribers.append(q)

        async def gen() -> Any:
            try:
                while True:
                    line = await asyncio.to_thread(q.get)
                    yield f"data: {line}\n\n"
            finally:
                with _sub_lock:
                    if q in _subscribers:
                        _subscribers.remove(q)

        return StreamingResponse(gen(), media_type="text/event-stream")

    @app.post("/api/login/start")
    @app.post("/api/login/start/")
    async def login_start(request: Request) -> dict[str, str]:
        _require_dashboard_auth(request)
        body = await request.json()
        if not isinstance(body, dict):
            raise HTTPException(400, "JSON object required")
        overrides = {str(k): str(v) for k, v in body.items() if v is not None}
        if not (overrides.get("BAND_ID") or "").strip():
            raise HTTPException(400, "BAND_ID is required")
        if not (overrides.get("START_DATE") or "").strip() or not (overrides.get("END_DATE") or "").strip():
            raise HTTPException(400, "START_DATE and END_DATE are required")

        global _login_save_event, _login_cancel_event, _login_running
        with _state_lock:
            if _active:
                raise HTTPException(409, "수집 실행 중에는 로그인 도우미를 시작할 수 없습니다.")
            if _login_running:
                raise HTTPException(409, "이미 로그인 브라우저가 실행 중입니다.")
            _login_save_event = threading.Event()
            _login_cancel_event = threading.Event()
            save_ev = _login_save_event
            cancel_ev = _login_cancel_event
            _login_running = True

        thread = threading.Thread(
            target=_login_worker,
            args=(overrides, save_ev, cancel_ev),
            daemon=True,
            name="dashboard_login",
        )
        thread.start()
        return {"status": "started"}

    @app.post("/api/login/save")
    @app.post("/api/login/save/")
    async def login_save(request: Request) -> dict[str, str]:
        _require_dashboard_auth(request)
        with _state_lock:
            if not _login_running or _login_save_event is None:
                raise HTTPException(409, "실행 중인 로그인 세션이 없습니다.")
            _login_save_event.set()
        return {"status": "save_requested"}

    @app.post("/api/login/cancel")
    @app.post("/api/login/cancel/")
    async def login_cancel(request: Request) -> dict[str, str]:
        _require_dashboard_auth(request)
        with _state_lock:
            if not _login_running or _login_cancel_event is None:
                raise HTTPException(409, "실행 중인 로그인 세션이 없습니다.")
            _login_cancel_event.set()
        return {"status": "cancel_requested"}

    @app.post("/api/settings/telegram")
    @app.post("/api/settings/telegram/")
    async def settings_telegram(request: Request) -> dict[str, Any]:
        _require_dashboard_auth(request)
        body = await request.json()
        if not isinstance(body, dict):
            raise HTTPException(400, "JSON object required")
        updates: dict[str, str] = {}
        for key in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "TELEGRAM_NOTIFY"):
            if key in body and body[key] is not None:
                updates[key] = str(body[key]).strip()
        if not updates:
            raise HTTPException(400, "TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID 또는 TELEGRAM_NOTIFY 중 하나 이상 필요")
        # Always apply to current process env (so run without restart works).
        apply_updates_to_environ(updates)

        # Persisting secrets to .env is opt-in and must be protected by DASHBOARD_SECRET.
        persisted = False
        if _dashboard_allow_env_write():
            secret = (os.getenv("DASHBOARD_SECRET") or "").strip()
            if not secret:
                raise HTTPException(403, "DASHBOARD_ALLOW_ENV_WRITE requires DASHBOARD_SECRET to be set")
            merge_env_file(default_dotenv_path(), updates)
            persisted = True

        return {"status": "saved", "keys": list(updates.keys()), "persisted": persisted}

    @app.post("/api/settings/telegram/test")
    @app.post("/api/settings/telegram/test/")
    async def settings_telegram_test(request: Request) -> dict[str, Any]:
        _require_dashboard_auth(request)
        body = await request.json()
        if not isinstance(body, dict):
            raise HTTPException(400, "JSON object required")
        token = (body.get("TELEGRAM_BOT_TOKEN") or os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
        chat_id = (body.get("TELEGRAM_CHAT_ID") or os.getenv("TELEGRAM_CHAT_ID") or "").strip()
        if not token or not chat_id:
            raise HTTPException(400, "TELEGRAM_BOT_TOKEN 및 TELEGRAM_CHAT_ID 필요")
        ok = send_telegram_with_credentials(token, chat_id, "Band 수집 대시보드 테스트 메시지입니다.")
        if not ok:
            raise HTTPException(502, "Telegram 전송 실패(API 또는 네트워크)")
        return {"status": "sent"}

    @app.post("/api/run")
    @app.post("/api/run/")
    async def run(request: Request) -> dict[str, str]:
        _require_dashboard_auth(request)

        body = await request.json()
        if not isinstance(body, dict):
            raise HTTPException(400, "JSON object required")
        overrides = {str(k): str(v) for k, v in body.items() if v is not None}
        if not (overrides.get("BAND_ID") or "").strip():
            raise HTTPException(400, "BAND_ID is required")

        global _active
        with _state_lock:
            if _login_running:
                raise HTTPException(409, "로그인 브라우저가 열려 있는 동안에는 수집을 시작할 수 없습니다.")
            if _active:
                raise HTTPException(409, "이미 수집 작업이 실행 중입니다.")
            _active = True

        thread = threading.Thread(target=_run_job, args=(overrides,), daemon=True)
        thread.start()
        return {"status": "started"}

    @app.get("/api/download/{token}")
    async def download(token: str) -> FileResponse:
        path = _downloads.get(token)
        if path is None or not path.is_file():
            raise HTTPException(404, "file not found or expired")
        try:
            path = path.resolve()
        except OSError as exc:  # noqa: BLE001
            raise HTTPException(404, "invalid path") from exc
        return FileResponse(path, filename=path.name, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    if _static.is_dir():
        app.mount("/static", StaticFiles(directory=str(_static)), name="static")

    return app


app = create_app()
