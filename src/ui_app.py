from __future__ import annotations

import logging
import threading
import os
import sys
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from PyQt6.QtCore import QDate, QThread, pyqtSignal
from PyQt6.QtCore import pyqtSlot
from PyQt6.QtCore import QSettings
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QPlainTextEdit,
    QSpinBox,
    QTextBrowser,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from src.collect_pipeline import run_collect
from src.config import load_config
from src.main import setup_logger
from src.runtime_env import apply_runtime_env
from src.session_login import run_login_session_interactive
from src.updater import check_for_update, download_setup, launch_setup_and_exit, open_release_page
from src import __version__ as APP_VERSION


class QtLogHandler(logging.Handler):
    def __init__(self, callback) -> None:
        super().__init__()
        self._callback = callback
        self.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))

    def emit(self, record: logging.LogRecord) -> None:
        self._callback(self.format(record))


class CollectorWorker(QThread):
    log = pyqtSignal(str)
    finished_ok = pyqtSignal(str)
    finished_error = pyqtSignal(str)

    def __init__(self, overrides: dict[str, str]) -> None:
        super().__init__()
        self.overrides = overrides

    def run(self) -> None:
        qt_handler: QtLogHandler | None = None
        try:
            config = load_config(self.overrides)
            logger = setup_logger(config.output_dir / "run_log.txt")
            qt_handler = QtLogHandler(self.log.emit)
            logger.addHandler(qt_handler)

            if self.isInterruptionRequested():
                self.finished_error.emit("중지되었습니다.")
                return

            result = run_collect(self.overrides, logger, config=config)

            if self.isInterruptionRequested():
                self.finished_error.emit("중지되었습니다.")
                return

            if result.success and result.report_path:
                self.finished_ok.emit(str(result.report_path))
            else:
                self.finished_error.emit(result.error_message or "실행 실패")
        except Exception as exc:  # noqa: BLE001
            self.finished_error.emit(f"실행 오류: {exc}")
        finally:
            if qt_handler is not None:
                logging.getLogger("banduscollector").removeHandler(qt_handler)


class UpdateCheckWorker(QThread):
    found = pyqtSignal(object)  # ReleaseInfo | None
    failed = pyqtSignal(str)

    def __init__(self, current_version: str) -> None:
        super().__init__()
        self.current_version = current_version

    def run(self) -> None:
        try:
            release = check_for_update(self.current_version)
            self.found.emit(release)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))


class UpdateDownloadWorker(QThread):
    progress = pyqtSignal(int, int)
    done = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, release) -> None:
        super().__init__()
        self.release = release

    def run(self) -> None:
        try:
            path = download_setup(
                self.release,
                on_progress=lambda done, total: self.progress.emit(int(done), int(total)),
            )
            self.done.emit(str(path))
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))


class LoginWorker(QThread):
    log = pyqtSignal(str)
    status = pyqtSignal(str)
    # Do not name this `finished` — that overrides QThread.finished and breaks callbacks.
    login_finished = pyqtSignal(bool, str)

    def __init__(self, config) -> None:  # config: AppConfig
        super().__init__()
        self.config = config
        self._save_event = threading.Event()
        self._cancel_event = threading.Event()
        self._last_error = ""

    def request_save(self) -> None:
        self._save_event.set()

    def request_cancel(self) -> None:
        self._cancel_event.set()

    def run(self) -> None:
        try:
            ok = run_login_session_interactive(
                self.config,
                lambda m: self.log.emit(str(m)),
                self._save_event,
                self._cancel_event,
                detach_playwright_after_save=True,
            )
            if ok:
                self.status.emit("로그인: 저장됨")
                self.login_finished.emit(True, str(self.config.session_state_path))
            else:
                self.status.emit("로그인: 취소됨")
                self.login_finished.emit(False, "")
        except Exception as exc:  # noqa: BLE001
            self._last_error = str(exc)
            self.log.emit(f"[오류] {exc}")
            self.status.emit("로그인: 오류")
            self.login_finished.emit(False, "")


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        load_dotenv()
        self._settings = QSettings("BandusCollector", "BandusCollector")
        self.worker: CollectorWorker | None = None
        self.last_report_path: str = ""
        self._init_ui()
        self._load_defaults()

    def _help(self) -> dict[str, str]:
        # 한 줄 요약 + 2~3줄 상세 (PyQt 전용)
        return {
            "BAND_ID": "수집할 밴드의 숫자 ID\n예: 68854565 (대한민국 구석구석)\n주소: www.band.us/band/68854565\n로그인/수집 모두 이 값으로 대상 밴드를 확인합니다.",
            "START_DATE": "수집 시작일(포함)\n이 날짜부터 작성된 게시글을 포함합니다.\n타임존은 TIMEZONE(기본 Asia/Seoul) 기준입니다.",
            "END_DATE": "수집 종료일(포함)\n이 날짜까지 작성된 게시글을 포함합니다.\n‘종료일=최신’이면 서버가 오늘 날짜로 자동 계산합니다.",
            "END_DATE_LATEST": "종료일을 오늘로 고정\n체크 시 END_DATE 입력이 비활성화되고 오늘로 계산됩니다.\n장기 수집 시 최신까지 자동 포함할 때 유용합니다.",
            "KEYWORDS": "키워드 필터(선택)\n쉼표로 여러 개 입력합니다.\n비우면 작성자 필터만으로 수집됩니다.",
            "AUTHORS": "작성자 필터(선택)\n쉼표로 여러 명 입력합니다.\n비우면 키워드 필터만으로 수집됩니다.",
            "POST_ID_DECREMENT_COLLECT": "post_id 순차 감소 수집(권장)\n피드를 스크롤하지 않고 /post/{id}를 직접 열어 누락을 줄입니다.\n기간이 길수록 자동 최대시도/시간예산을 늘리는 것이 좋습니다.",
            "POST_ID_DECREMENT_CONSECUTIVE_FAIL": "연속 실패 허용 횟수\n삭제/비공개/권한 문제로 연속 실패가 누적될 때 중단합니다.\n값이 너무 작으면 기간 도달 전에 멈출 수 있습니다.",
            "POST_ID_DECREMENT_MAX_ATTEMPTS": "최대 시도 횟수\npost_id를 얼마나 내려가며 열어볼지 상한입니다.\n자동(기간 기반)을 끄면 이 값이 그대로 적용됩니다.",
            "POST_ID_DECREMENT_TIME_BUDGET_SECONDS": "시간 예산(초)\npost_id 수집 단계에 허용할 최대 시간입니다.\n자동(기간 기반)을 끄면 이 값이 그대로 적용됩니다.",
            "AUTO_LIMITS": "피드 상한 자동 계산(고급/호환)\n기간과 일 평균 게시글 수로 FEED_COLLECT_MAX_URLS/MAX_RECENT_POSTS를 자동 설정합니다.\npost_id 수집을 끈 경우에 의미가 큽니다.",
            "AVG_POSTS_PER_DAY": "일 평균 게시글 수(자동 계산용)\n기간 길이에 따른 목표치 계산에 사용됩니다.\n보수적으로 잡으면 수집 시간이 줄고, 낮게 잡으면 누락 위험이 있습니다.",
            "COLLECT_UNTIL_RANGE": "기간 내 최대한 모두 수집(피드 기반)\n피드 스크롤로 URL을 최대한 모은 뒤 상세 파싱합니다.\nBand 피드 자체가 건너뛰면 물리적 한계가 있습니다.",
            "FEED_COLLECT_MAX_URLS": "피드에서 모을 URL 목표치\n기간 내 글이 많을 때 너무 작으면 누락이 생길 수 있습니다.\n자동 계산 ON이면 서버가 기간 기반으로 조정합니다.",
            "MAX_RECENT_POSTS": "최근 게시글 캡(피드 기반)\n피드 수집이 너무 과거로 내려가지 않게 제한합니다.\n자동 계산 ON이면 서버가 함께 조정합니다.",
            "BROWSER_COLLECT_MODE": "브라우저 수집 방식\nmodal/hybrid/list/manual 중 선택합니다.\npost_id 수집 ON일 때는 안정성을 위해 modal을 권장합니다.",
            "SESSION_MODE": "브라우저 세션 유지 방식\nkeep_playwright_open: 이미지 다운로드까지 같은 세션 사용.\nclose_after_run: 실행 후 브라우저를 정리합니다.",
            "LOGIN_OPEN": "로그인 브라우저 열기\n자동화 창을 열어 직접 로그인 후 밴드 게시 화면까지 이동합니다.\n준비가 되면 ‘세션 저장’을 누르세요.",
            "LOGIN_SAVE": "세션 저장\n현재 로그인 상태 쿠키를 session_state.json으로 저장합니다.\n저장 후 수집 실행 시 이 세션을 재사용합니다.",
            "LOGIN_CANCEL": "로그인 취소\n세션 저장 없이 로그인 도우미를 종료합니다.\n브라우저는 상황에 따라 직접 닫아주세요.",
        }

    def _label_with_help(self, key: str, title: str) -> QWidget:
        w = QWidget()
        row = QHBoxLayout(w)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        lab = QLabel(title)
        btn = QPushButton("?")
        btn.setFixedSize(22, 22)
        btn.setObjectName("HelpButton")
        help_text = self._help().get(key, "")

        def show_help() -> None:
            if not help_text:
                return
            QToolTip.showText(btn.mapToGlobal(btn.rect().bottomRight()), help_text, btn)

        btn.clicked.connect(show_help)
        row.addWidget(lab)
        row.addWidget(btn)
        row.addStretch(1)
        return w

    def _apply_theme(self, theme: str) -> None:
        theme = theme if theme in {"light", "dark"} else "light"
        self._settings.setValue("theme", theme)

        accent = "#00C73C"  # Band 느낌의 그린 포인트(근사값)
        if theme == "dark":
            bg = "#121416"
            panel = "#1A1D20"
            text = "#E6E6E6"
            border = "#2A2E33"
        else:
            bg = "#F6F7F9"
            panel = "#FFFFFF"
            text = "#222222"
            border = "#D7DDE3"

        qss = f"""
        QWidget {{
          background: {bg};
          color: {text};
          font-size: 10.5pt;
        }}
        QLineEdit, QDateEdit, QSpinBox, QPlainTextEdit, QComboBox {{
          background: {panel};
          border: 1px solid {border};
          border-radius: 6px;
          padding: 6px;
        }}
        QLineEdit:focus, QDateEdit:focus, QSpinBox:focus, QPlainTextEdit:focus, QComboBox:focus {{
          border: 2px solid {accent};
        }}
        QPushButton {{
          background: {panel};
          border: 1px solid {border};
          border-radius: 8px;
          padding: 6px 10px;
        }}
        QPushButton:hover {{
          border: 1px solid {accent};
        }}
        QPushButton:pressed {{
          background: rgba(0, 199, 60, 0.12);
        }}
        QPushButton#HelpButton {{
          border-radius: 11px;
          padding: 0px;
          font-weight: bold;
        }}
        QPushButton:disabled {{
          color: rgba(127,127,127,0.8);
        }}
        """
        QApplication.instance().setStyleSheet(qss)  # type: ignore[union-attr]

    def _init_ui(self) -> None:
        self.setWindowTitle(f"네이버밴드 게시글 수집기 v{APP_VERSION}")
        self._apply_window_icon()
        self.resize(920, 700)

        root = QWidget()
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)

        # Theme selector + usage + contact + update
        theme_row = QHBoxLayout()
        self.usage_btn = QPushButton("사용방법")
        self.usage_btn.setToolTip("밴드 게시글 수집기 사용 안내를 엽니다.")
        self.contact_btn = QPushButton("개발자문의")
        self.contact_btn.setToolTip("개선 제안·오류 제보 안내를 엽니다.")
        self.theme_dark_checkbox = QCheckBox("다크 테마")
        self.update_check_btn = QPushButton("업데이트 확인")
        self.update_check_btn.setToolTip("GitHub Release에서 최신 설치본을 확인합니다.")
        self.update_status_label = QLabel(f"버전 v{APP_VERSION}")
        theme_row.addWidget(self.usage_btn)
        theme_row.addWidget(self.contact_btn)
        theme_row.addWidget(self.theme_dark_checkbox)
        theme_row.addStretch(1)
        theme_row.addWidget(self.update_status_label)
        theme_row.addWidget(self.update_check_btn)
        layout.addLayout(theme_row)

        form = QFormLayout()
        self.band_id_combo = QComboBox()
        self.band_id_combo.setEditable(True)
        self.band_id_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.band_id_combo.setPlaceholderText("예: 68854565 (대한민국 구석구석)")
        self.start_date_edit = QDateEdit(calendarPopup=True)
        self.end_date_edit = QDateEdit(calendarPopup=True)
        self.start_date_edit.setDisplayFormat("yyyy-MM-dd")
        self.end_date_edit.setDisplayFormat("yyyy-MM-dd")
        self.end_date_latest_checkbox = QCheckBox("종료일=최신(오늘)")
        self.end_date_latest_checkbox.setToolTip("체크하면 END_DATE를 오늘로 고정하고 입력을 비활성화합니다.")
        self.end_date_latest_checkbox.toggled.connect(self._on_end_date_latest_toggled)
        self.keywords_edit = QLineEdit()
        self.authors_edit = QLineEdit()
        # post_id 기반 수집(권장)
        self.post_id_decrement_checkbox = QCheckBox("post_id 순차 감소로 수집 (누락 최소화)")
        self.post_id_decrement_checkbox.setToolTip("피드를 스크롤하지 않고 /post/{id}를 직접 열어 수집합니다.")
        self.post_id_decrement_checkbox.toggled.connect(self._on_post_id_decrement_toggled)

        self.dec_fail_spin = QSpinBox()
        self.dec_fail_spin.setRange(1, 500)
        self.dec_fail_spin.setValue(30)
        self.dec_fail_spin.setToolTip("연속 404/권한 실패 허용 횟수(기본 30).")

        self.dec_max_auto = QCheckBox("최대 시도 자동(기간 기반)")
        self.dec_max_auto.setToolTip("체크하면 기간 길이에 맞춰 최대 시도 횟수를 자동 계산합니다.")
        self.dec_max_auto.toggled.connect(self._on_dec_auto_toggled)
        self.dec_max_spin = QSpinBox()
        self.dec_max_spin.setRange(0, 500000)
        self.dec_max_spin.setValue(2000)
        self.dec_max_spin.setToolTip("post_id를 몇 개까지 내려가며 시도할지 상한입니다.")

        self.dec_time_auto = QCheckBox("시간 예산 자동(기간 기반)")
        self.dec_time_auto.setToolTip("체크하면 기간 길이에 맞춰 시간 예산(초)을 자동 계산합니다.")
        self.dec_time_auto.toggled.connect(self._on_dec_auto_toggled)
        self.dec_time_spin = QSpinBox()
        self.dec_time_spin.setRange(30, 7200)
        self.dec_time_spin.setValue(600)
        self.dec_time_spin.setToolTip("post_id 수집 단계 시간 예산(초). 예산이 먼저 끝나면 그 시점에서 중단합니다.")

        # 고급/호환(피드 기반) 옵션은 유지하되, post_id ON일 때는 덜 중요하므로 아래로 배치
        self.auto_limits_checkbox = QCheckBox("상한 자동 계산(기간 기반) [고급/호환]")
        self.auto_limits_checkbox.toggled.connect(self._on_auto_limits_toggled)
        self.avg_posts_spin = QSpinBox()
        self.avg_posts_spin.setRange(1, 200)
        self.avg_posts_spin.setValue(20)
        self.collect_until_checkbox = QCheckBox("기간 내 최대한 모두 수집(피드 기반) [고급/호환]")
        self.collect_until_checkbox.toggled.connect(self._on_collect_until_toggled)
        self.max_posts_label = QLabel("FEED_COLLECT_MAX_URLS (최근 게시글 목표)")
        self.max_posts_spin = QSpinBox()
        self.max_posts_spin.setRange(500, 500000)
        self.max_posts_spin.setValue(50000)
        self.max_recent_label = QLabel("MAX_RECENT_POSTS (최근 최대 게시글 수)")
        self.max_recent_spin = QSpinBox()
        self.max_recent_spin.setRange(0, 500000)
        self.max_recent_spin.setValue(120)
        self.collect_mode_combo = QComboBox()
        self.collect_mode_combo.addItems(["hybrid", "modal", "list", "manual"])
        self.session_mode_combo = QComboBox()
        self.session_mode_combo.addItems(["keep_playwright_open", "close_after_run"])

        form.addRow(self._label_with_help("BAND_ID", "BAND_ID"), self.band_id_combo)
        form.addRow(self._label_with_help("START_DATE", "START_DATE"), self.start_date_edit)
        form.addRow(self._label_with_help("END_DATE", "END_DATE"), self.end_date_edit)
        form.addRow("", self.end_date_latest_checkbox)
        form.addRow(self._label_with_help("KEYWORDS", "KEYWORDS(쉼표)"), self.keywords_edit)
        form.addRow(self._label_with_help("AUTHORS", "AUTHORS(쉼표)"), self.authors_edit)
        form.addRow("", self.post_id_decrement_checkbox)
        form.addRow(self._label_with_help("POST_ID_DECREMENT_CONSECUTIVE_FAIL", "POST_ID_DECREMENT_CONSECUTIVE_FAIL"), self.dec_fail_spin)
        form.addRow("", self.dec_max_auto)
        form.addRow(self._label_with_help("POST_ID_DECREMENT_MAX_ATTEMPTS", "POST_ID_DECREMENT_MAX_ATTEMPTS"), self.dec_max_spin)
        form.addRow("", self.dec_time_auto)
        form.addRow(self._label_with_help("POST_ID_DECREMENT_TIME_BUDGET_SECONDS", "POST_ID_DECREMENT_TIME_BUDGET_SECONDS"), self.dec_time_spin)

        form.addRow("", self.auto_limits_checkbox)
        form.addRow(self._label_with_help("AVG_POSTS_PER_DAY", "AVG_POSTS_PER_DAY"), self.avg_posts_spin)
        form.addRow("", self.collect_until_checkbox)
        form.addRow(self._label_with_help("FEED_COLLECT_MAX_URLS", self.max_posts_label.text()), self.max_posts_spin)
        form.addRow(self._label_with_help("MAX_RECENT_POSTS", self.max_recent_label.text()), self.max_recent_spin)
        form.addRow(self._label_with_help("BROWSER_COLLECT_MODE", "BROWSER_COLLECT_MODE"), self.collect_mode_combo)
        form.addRow(self._label_with_help("SESSION_MODE", "SESSION_MODE"), self.session_mode_combo)
        layout.addLayout(form)

        # Login helper (session_state.json)
        login_row = QHBoxLayout()
        self.login_open_btn = QPushButton("로그인 브라우저 열기")
        self.login_save_btn = QPushButton("세션 저장")
        self.login_cancel_btn = QPushButton("취소")
        self.login_status_label = QLabel("로그인: 대기")
        self.login_save_btn.setEnabled(False)
        self.login_cancel_btn.setEnabled(False)
        # add help to login buttons via tooltips
        self.login_open_btn.setToolTip(self._help().get("LOGIN_OPEN", ""))
        self.login_save_btn.setToolTip(self._help().get("LOGIN_SAVE", ""))
        self.login_cancel_btn.setToolTip(self._help().get("LOGIN_CANCEL", ""))
        login_row.addWidget(self.login_open_btn)
        login_row.addWidget(self.login_save_btn)
        login_row.addWidget(self.login_cancel_btn)
        login_row.addWidget(self.login_status_label)
        layout.addLayout(login_row)

        btn_row = QHBoxLayout()
        self.run_btn = QPushButton("수집 실행")
        self.stop_btn = QPushButton("중지")
        self.open_report_btn = QPushButton("결과 파일 폴더 열기")
        self.stop_btn.setEnabled(False)
        self.open_report_btn.setEnabled(False)
        btn_row.addWidget(self.run_btn)
        btn_row.addWidget(self.stop_btn)
        btn_row.addWidget(self.open_report_btn)
        layout.addLayout(btn_row)

        self.status_label = QLabel("대기 중")
        layout.addWidget(self.status_label)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        layout.addWidget(self.log_view)

        self.run_btn.clicked.connect(self._start_collect)
        self.stop_btn.clicked.connect(self._stop_collect)
        self.open_report_btn.clicked.connect(self._open_report_dir)
        self.login_open_btn.clicked.connect(self._start_login_browser)
        self.login_save_btn.clicked.connect(self._request_login_save)
        self.login_cancel_btn.clicked.connect(self._request_login_cancel)
        self.update_check_btn.clicked.connect(lambda: self._check_for_updates(manual=True))
        self.usage_btn.clicked.connect(self._show_usage_guide)
        self.contact_btn.clicked.connect(self._show_developer_contact)

        # Apply persisted theme
        saved_theme = str(self._settings.value("theme", "light"))
        theme = saved_theme if saved_theme in {"light", "dark"} else "light"
        self.theme_dark_checkbox.setChecked(theme == "dark")
        self._apply_theme("dark" if self.theme_dark_checkbox.isChecked() else "light")
        self.theme_dark_checkbox.toggled.connect(lambda checked: self._apply_theme("dark" if checked else "light"))

    def _load_defaults(self) -> None:
        self._load_band_id_history()
        env_band_id = os.getenv("BAND_ID", "").strip()
        if env_band_id:
            self.band_id_combo.setCurrentText(env_band_id)
        self.keywords_edit.setText(os.getenv("KEYWORDS", ""))
        self.authors_edit.setText(os.getenv("AUTHORS", ""))
        # Default: post_id 감소 수집 ON
        dec_on = os.getenv("POST_ID_DECREMENT_COLLECT", "true").strip().lower() in {"1", "true", "yes", "y", "on"}
        self.post_id_decrement_checkbox.setChecked(dec_on)
        self.dec_fail_spin.setValue(int(os.getenv("POST_ID_DECREMENT_CONSECUTIVE_FAIL", "30") or "30"))
        self.dec_max_spin.setValue(int(os.getenv("POST_ID_DECREMENT_MAX_ATTEMPTS", "2000") or "2000"))
        self.dec_time_spin.setValue(int(os.getenv("POST_ID_DECREMENT_TIME_BUDGET_SECONDS", "600") or "600"))
        # Default: 자동 계산 사용(기간 기반). 값이 env에 명시돼 있으면 자동 해제.
        self.dec_max_auto.setChecked(not bool(os.getenv("POST_ID_DECREMENT_MAX_ATTEMPTS", "").strip()))
        self.dec_time_auto.setChecked(not bool(os.getenv("POST_ID_DECREMENT_TIME_BUDGET_SECONDS", "").strip()))
        self._on_dec_auto_toggled(True)

        collect_until = os.getenv("COLLECT_UNTIL_RANGE", "true").strip().lower() in {"1", "true", "yes", "y"}
        self.collect_until_checkbox.setChecked(collect_until)
        self.max_posts_spin.setValue(int(os.getenv("FEED_COLLECT_MAX_URLS", "50000")))

        cm = os.getenv("BROWSER_COLLECT_MODE", "hybrid")
        sm = os.getenv("SESSION_MODE", "keep_playwright_open")
        self.collect_mode_combo.setCurrentText(cm)
        self.session_mode_combo.setCurrentText(sm)
        self.max_recent_spin.setValue(int(os.getenv("MAX_RECENT_POSTS", "120") or "120"))
        auto_limits = os.getenv("AUTO_LIMITS", "true").strip().lower() in {"1", "true", "yes", "y", "on"}
        self.auto_limits_checkbox.setChecked(auto_limits)
        self.avg_posts_spin.setValue(int(os.getenv("AVG_POSTS_PER_DAY", "20") or "20"))
        self._on_auto_limits_toggled(auto_limits)

        start_str = os.getenv("START_DATE", datetime.now().strftime("%Y-%m-%d"))
        end_str = os.getenv("END_DATE", datetime.now().strftime("%Y-%m-%d"))
        self.start_date_edit.setDate(QDate.fromString(start_str, "yyyy-MM-dd"))
        self.end_date_edit.setDate(QDate.fromString(end_str, "yyyy-MM-dd"))
        # Default: 종료일=최신(오늘) ON
        raw_end_latest = os.getenv("END_DATE_LATEST", "").strip()
        end_latest = True if raw_end_latest == "" else (raw_end_latest.lower() in {"1", "true", "yes", "y", "on"})
        self.end_date_latest_checkbox.setChecked(end_latest)
        self._on_end_date_latest_toggled(end_latest)

        # If decrement mode is on, prefer modal (stable).
        if self.post_id_decrement_checkbox.isChecked():
            self.collect_mode_combo.setCurrentText("modal")
        self._on_post_id_decrement_toggled(self.post_id_decrement_checkbox.isChecked())

        # Login worker state
        self._login_worker: LoginWorker | None = None
        self._update_check_worker: UpdateCheckWorker | None = None
        self._update_download_worker: UpdateDownloadWorker | None = None
        self._pending_release = None

        # Optional startup update check (non-blocking).
        if (os.getenv("UPDATE_CHECK_ON_START") or "true").strip().lower() in {"1", "true", "yes", "y", "on"}:
            from PyQt6.QtCore import QTimer

            QTimer.singleShot(1500, lambda: self._check_for_updates(manual=False))

    def _usage_guide_html(self) -> str:
        return f"""
        <h2>밴드 게시글 수집기 사용방법</h2>
        <p>지정 기간의 네이버 Band 게시글을 수집해 엑셀로 저장합니다. (버전 v{APP_VERSION})</p>

        <h3>1. 기본 준비</h3>
        <ol>
          <li><b>BAND_ID</b>를 입력합니다. 예: <code>68854565</code> (대한민국 구석구석)<br>
              주소: <code>https://www.band.us/band/68854565</code></li>
          <li><b>START_DATE</b> / <b>END_DATE</b>를 설정합니다. 종료일을 오늘로 두려면 「종료일=최신(오늘)」을 체크하세요.</li>
          <li>필요하면 <b>KEYWORDS</b>, <b>AUTHORS</b>를 쉼표로 구분해 입력합니다. 비우면 해당 필터는 적용되지 않습니다.</li>
        </ol>

        <h3>2. 로그인 (권장)</h3>
        <ol>
          <li>상단의 <b>로그인 브라우저 열기</b>를 누릅니다.</li>
          <li>열린 브라우저에서 Band에 직접 로그인한 뒤, 해당 밴드 게시글 목록까지 이동합니다.</li>
          <li>주소창이 <code>.../band/숫자/post</code> 형태인지 확인한 다음 <b>세션 저장</b>을 누릅니다.</li>
          <li>저장된 세션은 이후 수집에 재사용됩니다. (비밀번호를 프로그램에 저장하지 않는 방식)</li>
        </ol>

        <h3>3. 수집 실행</h3>
        <ol>
          <li>권장: <b>post_id 순차 감소로 수집</b>을 켭니다. (피드 점프로 인한 누락을 줄입니다)</li>
          <li><b>수집 실행</b>을 누르면 로그가 아래에 표시됩니다.</li>
          <li>완료되면 엑셀 리포트와 이미지가 결과 폴더에 저장됩니다. <b>결과 파일 폴더 열기</b>로 확인할 수 있습니다.</li>
          <li><b>중지</b>는 현재 단계가 끝난 뒤 안전하게 반영됩니다.</li>
        </ol>

        <h3>4. 결과물</h3>
        <ul>
          <li>엑셀: <code>output/report_YYYYMMDD_YYYYMMDD.xlsx</code></li>
          <li>이미지: <code>output/images/...</code></li>
          <li>실행 로그: <code>output/run_log.txt</code></li>
        </ul>

        <h3>5. 팁</h3>
        <ul>
          <li>Band 페이지가 느리게 뜰 때는 잠시 기다려 주세요. 프로그램이 콘텐츠가 보일 때까지 대기합니다.</li>
          <li>최신 설치본은 상단 <b>업데이트 확인</b>으로 받을 수 있습니다.</li>
          <li>상세 문서: GitHub Release / README</li>
        </ul>
        """

    def _show_usage_guide(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle("사용방법")
        dialog.resize(640, 560)
        layout = QVBoxLayout(dialog)
        browser = QTextBrowser()
        browser.setOpenExternalLinks(True)
        browser.setHtml(self._usage_guide_html())
        layout.addWidget(browser)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.exec()

    def _developer_contact_html(self) -> str:
        return f"""
        <h2>개발자 문의 / Developer Contact</h2>
        <p>버전 v{APP_VERSION}</p>

        <h3>한국어</h3>
        <p>프로그램 <b>개선 사항</b>이나 <b>오류 내용</b>을 전달하실 때는 아래 이메일로 연락 바랍니다.</p>
        <p><b>이메일:</b> <a href="mailto:Lycian44@gmail.com">Lycian44@gmail.com</a></p>
        <p>가능하면 아래 정보를 함께 보내 주세요.</p>
        <ul>
          <li>사용 중인 프로그램 버전</li>
          <li>발생 시각과 진행하던 작업(로그인/수집 등)</li>
          <li>오류 메시지 또는 화면 설명</li>
          <li><code>output/run_log.txt</code> 내용(개인정보가 포함되지 않도록 확인 후)</li>
        </ul>

        <hr>

        <h3>English</h3>
        <p>For <b>improvement suggestions</b> or to report <b>errors/bugs</b>, please contact:</p>
        <p><b>Email:</b> <a href="mailto:Lycian44@gmail.com">Lycian44@gmail.com</a></p>
        <p>If possible, please include:</p>
        <ul>
          <li>App version you are using</li>
          <li>When it happened and what you were doing (login, collect, etc.)</li>
          <li>Error message or a short description of the screen</li>
          <li><code>output/run_log.txt</code> (after removing any personal information)</li>
        </ul>
        """

    def _show_developer_contact(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle("개발자문의")
        dialog.resize(560, 460)
        layout = QVBoxLayout(dialog)
        browser = QTextBrowser()
        browser.setOpenExternalLinks(True)
        browser.setHtml(self._developer_contact_html())
        layout.addWidget(browser)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.exec()

    def _check_for_updates(self, *, manual: bool) -> None:
        if self._update_check_worker is not None and self._update_check_worker.isRunning():
            if manual:
                QMessageBox.information(self, "업데이트", "이미 업데이트 확인 중입니다.")
            return
        if self._update_download_worker is not None and self._update_download_worker.isRunning():
            if manual:
                QMessageBox.information(self, "업데이트", "이미 다운로드 중입니다.")
            return

        self.update_check_btn.setEnabled(False)
        self.update_status_label.setText("업데이트 확인 중…")
        if manual:
            self._append_log("[업데이트] GitHub Release 확인 중…")

        worker = UpdateCheckWorker(APP_VERSION)
        self._update_check_worker = worker
        worker.found.connect(lambda release: self._on_update_check_found(release, manual=manual))
        worker.failed.connect(lambda err: self._on_update_check_failed(err, manual=manual))
        worker.start()

    @pyqtSlot(object)
    def _on_update_check_found(self, release, *, manual: bool = True) -> None:
        self.update_check_btn.setEnabled(True)
        self._update_check_worker = None
        if release is None:
            self.update_status_label.setText(f"최신 버전입니다 (v{APP_VERSION})")
            if manual:
                QMessageBox.information(self, "업데이트", f"이미 최신 버전입니다.\n현재: v{APP_VERSION}")
            return

        self._pending_release = release
        self.update_status_label.setText(f"새 버전 있음: v{release.version}")
        self._append_log(f"[업데이트] 새 버전 발견: v{release.version} ({release.setup_name})")
        detail = (release.body or "").strip()
        if len(detail) > 600:
            detail = detail[:600] + "…"
        msg = (
            f"새 버전 v{release.version} 이(가) 있습니다.\n"
            f"현재: v{APP_VERSION}\n\n"
            f"{detail}\n\n"
            "지금 설치 파일을 내려받아 업데이트를 진행할까요?"
        )
        ans = QMessageBox.question(
            self,
            "업데이트 가능",
            msg,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if ans == QMessageBox.StandardButton.Yes:
            self._start_update_download(release)

    def _on_update_check_failed(self, err: str, *, manual: bool = True) -> None:
        self.update_check_btn.setEnabled(True)
        self._update_check_worker = None
        self.update_status_label.setText(f"버전 v{APP_VERSION}")
        self._append_log(f"[업데이트] 확인 실패: {err}")
        if manual:
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Warning)
            box.setWindowTitle("업데이트 확인 실패")
            box.setText(err)
            open_btn = box.addButton("Release 페이지 열기", QMessageBox.ButtonRole.ActionRole)
            box.addButton(QMessageBox.StandardButton.Ok)
            box.exec()
            if box.clickedButton() is open_btn:
                open_release_page(None)

    def _start_update_download(self, release) -> None:
        self.update_check_btn.setEnabled(False)
        self.update_status_label.setText(f"다운로드 중… v{release.version}")
        self._append_log(f"[업데이트] 다운로드 시작: {release.setup_url}")
        worker = UpdateDownloadWorker(release)
        self._update_download_worker = worker
        worker.progress.connect(self._on_update_progress)
        worker.done.connect(self._on_update_downloaded)
        worker.failed.connect(self._on_update_download_failed)
        worker.start()

    @pyqtSlot(int, int)
    def _on_update_progress(self, done: int, total: int) -> None:
        if total > 0:
            pct = int(done * 100 / total)
            self.update_status_label.setText(f"다운로드 중… {pct}%")
        else:
            mb = done / (1024 * 1024)
            self.update_status_label.setText(f"다운로드 중… {mb:.1f} MB")

    @pyqtSlot(str)
    def _on_update_downloaded(self, setup_path: str) -> None:
        self._update_download_worker = None
        self.update_check_btn.setEnabled(True)
        self.update_status_label.setText("설치 프로그램 실행 준비")
        self._append_log(f"[업데이트] 다운로드 완료: {setup_path}")
        ans = QMessageBox.question(
            self,
            "업데이트 설치",
            "설치 파일 다운로드가 완료되었습니다.\n\n"
            "확인 시:\n"
            "1) 설치 프로그램이 실행되고\n"
            "2) 현재 실행 중인 프로그램은 자동 종료됩니다.\n"
            "3) 설치 과정에서 이전 버전을 제거한 뒤 새 버전을 설치합니다.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        try:
            # Start installer after a short delay, then quit this process immediately.
            launch_setup_and_exit(Path(setup_path), delay_seconds=2)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "업데이트 실행 실패", str(exc))
            return
        self._append_log("[업데이트] 설치 프로그램 예약됨 — 앱을 종료합니다.")
        self.update_status_label.setText("업데이트 설치를 위해 종료합니다…")
        QApplication.instance().quit()  # type: ignore[union-attr]

    def _on_update_download_failed(self, err: str) -> None:
        self._update_download_worker = None
        self.update_check_btn.setEnabled(True)
        self.update_status_label.setText(f"버전 v{APP_VERSION}")
        self._append_log(f"[업데이트] 다운로드 실패: {err}")
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("업데이트 다운로드 실패")
        box.setText(err)
        open_btn = box.addButton("Release 페이지 열기", QMessageBox.ButtonRole.ActionRole)
        box.addButton(QMessageBox.StandardButton.Ok)
        box.exec()
        if box.clickedButton() is open_btn:
            open_release_page(self._pending_release)

    def _set_login_buttons(self, running: bool) -> None:
        self.login_open_btn.setEnabled(not running)
        self.login_save_btn.setEnabled(running)
        self.login_cancel_btn.setEnabled(running)

    @pyqtSlot(str)
    def _set_login_status(self, text: str) -> None:
        self.login_status_label.setText(text)

    def _start_login_browser(self) -> None:
        if self._login_worker is not None and self._login_worker.isRunning():
            QMessageBox.information(self, "로그인", "이미 로그인 브라우저가 실행 중입니다.")
            return
        band_id_raw = self.band_id_combo.currentText().strip()
        band_id = self._parse_band_id(band_id_raw)
        if not band_id:
            QMessageBox.warning(self, "입력 오류", "BAND_ID를 입력하세요.")
            return
        self._remember_band_id(band_id_raw)

        overrides = {
            "BAND_ID": band_id,
            "START_DATE": self.start_date_edit.date().toString("yyyy-MM-dd"),
            "END_DATE": self.end_date_edit.date().toString("yyyy-MM-dd"),
            "END_DATE_LATEST": "true" if self.end_date_latest_checkbox.isChecked() else "false",
        }
        try:
            config = load_config(overrides)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "설정 오류", f"설정 로드 실패: {exc}")
            return
        self._login_worker = LoginWorker(config)
        self._login_worker.log.connect(lambda m: self._append_log(f"[로그인] {m}"))
        self._login_worker.status.connect(self._set_login_status)
        self._login_worker.login_finished.connect(self._on_login_finished)

        self._set_login_status("로그인: 브라우저 여는 중…")
        self._set_login_buttons(True)
        self._append_log("[로그인] 브라우저 실행 요청")
        self._login_worker.start()

    def _request_login_save(self) -> None:
        if self._login_worker is None:
            return
        self._append_log("[로그인] 세션 저장 요청")
        self._login_worker.request_save()

    def _request_login_cancel(self) -> None:
        if self._login_worker is None:
            return
        self._append_log("[로그인] 취소 요청")
        self._login_worker.request_cancel()

    @pyqtSlot(bool, str)
    def _on_login_finished(self, ok: bool, session_path: str) -> None:
        err = ""
        if self._login_worker is not None:
            err = getattr(self._login_worker, "_last_error", "") or ""
        self._set_login_buttons(False)
        if ok and session_path:
            self._append_log(f"[로그인] 세션 저장 완료: {session_path}")
        elif err:
            QMessageBox.warning(
                self,
                "로그인 브라우저 오류",
                "브라우저를 열지 못했습니다.\n\n"
                f"{err}\n\n"
                "해결: 프로젝트에서 `python -m playwright install chromium` 실행 후 다시 시도하세요.",
            )
        self._login_worker = None

    def _on_end_date_latest_toggled(self, checked: bool) -> None:
        self.end_date_edit.setEnabled(not checked)
        if checked:
            self.end_date_edit.setDate(QDate.currentDate())

    def _on_collect_until_toggled(self, checked: bool) -> None:
        if checked:
            self.max_posts_label.setText("FEED_COLLECT_MAX_URLS (최근 게시글 목표)")
            self.max_posts_spin.setRange(500, 500000)
            if self.max_posts_spin.value() < 500:
                self.max_posts_spin.setValue(50000)
        else:
            self.max_posts_label.setText("MODAL_MAX_POSTS")
            self.max_posts_spin.setRange(1, 5000)
            if self.max_posts_spin.value() > 5000:
                self.max_posts_spin.setValue(20)

    def _on_auto_limits_toggled(self, checked: bool) -> None:
        self.avg_posts_spin.setEnabled(checked)
        self.max_posts_spin.setEnabled(not checked)
        self.max_recent_spin.setEnabled(not checked)

    def _on_dec_auto_toggled(self, checked: bool) -> None:
        self.dec_max_spin.setEnabled(not self.dec_max_auto.isChecked())
        self.dec_time_spin.setEnabled(not self.dec_time_auto.isChecked())

    def _on_post_id_decrement_toggled(self, checked: bool) -> None:
        # When post_id mode is on, force modal and de-emphasize feed settings.
        if checked:
            self.collect_mode_combo.setCurrentText("modal")
        self.collect_mode_combo.setEnabled(not checked)

    def _gather_env_overrides(self) -> dict[str, str]:
        band_id_raw = self.band_id_combo.currentText().strip()
        band_id = self._parse_band_id(band_id_raw)
        base = {
            "BAND_ID": band_id,
            "START_DATE": self.start_date_edit.date().toString("yyyy-MM-dd"),
            "END_DATE": self.end_date_edit.date().toString("yyyy-MM-dd"),
            "END_DATE_LATEST": "true" if self.end_date_latest_checkbox.isChecked() else "false",
            "KEYWORDS": self.keywords_edit.text().strip(),
            "AUTHORS": self.authors_edit.text().strip(),
            "BROWSER_COLLECT_MODE": self.collect_mode_combo.currentText(),
            "SESSION_MODE": self.session_mode_combo.currentText(),
            "MAX_RECENT_POSTS": str(self.max_recent_spin.value()),
            "AUTO_LIMITS": "true" if self.auto_limits_checkbox.isChecked() else "false",
            "AVG_POSTS_PER_DAY": str(self.avg_posts_spin.value()),
            "POST_ID_DECREMENT_COLLECT": "true" if self.post_id_decrement_checkbox.isChecked() else "false",
            "POST_ID_DECREMENT_CONSECUTIVE_FAIL": str(self.dec_fail_spin.value()),
        }
        if not self.dec_max_auto.isChecked():
            base["POST_ID_DECREMENT_MAX_ATTEMPTS"] = str(self.dec_max_spin.value())
        if not self.dec_time_auto.isChecked():
            base["POST_ID_DECREMENT_TIME_BUDGET_SECONDS"] = str(self.dec_time_spin.value())
        if self.collect_until_checkbox.isChecked():
            cap = str(self.max_posts_spin.value())
            base["COLLECT_UNTIL_RANGE"] = "true"
            base["FEED_COLLECT_MAX_URLS"] = cap
            base["MODAL_MAX_POSTS"] = cap
        else:
            base["COLLECT_UNTIL_RANGE"] = "false"
            base["MODAL_MAX_POSTS"] = str(self.max_posts_spin.value())
        return base

    def _parse_band_id(self, text: str) -> str:
        t = (text or "").strip()
        if not t:
            return ""
        digits = []
        for ch in t:
            if ch.isdigit():
                digits.append(ch)
            else:
                break
        return "".join(digits)

    def _load_band_id_history(self) -> None:
        items = self._settings.value("band_id_history", [])
        if isinstance(items, str):
            items = [items]
        if not isinstance(items, list):
            items = []
        self.band_id_combo.clear()
        for it in items[:20]:
            s = str(it).strip()
            if s:
                self.band_id_combo.addItem(s)

    def _remember_band_id(self, display_text: str) -> None:
        s = (display_text or "").strip()
        if not s:
            return
        # Ensure it starts with a numeric band id.
        if not self._parse_band_id(s):
            return
        items = self._settings.value("band_id_history", [])
        if isinstance(items, str):
            items = [items]
        if not isinstance(items, list):
            items = []
        normalized = [str(x).strip() for x in items if str(x).strip()]
        if s in normalized:
            normalized.remove(s)
        normalized.insert(0, s)
        normalized = normalized[:20]
        self._settings.setValue("band_id_history", normalized)
        self._load_band_id_history()
        self.band_id_combo.setCurrentText(s)

    def _apply_window_icon(self) -> None:
        from PyQt6.QtGui import QIcon

        candidates: list[Path] = []
        # Packaged onedir: we copy app_icon.ico next to the exe.
        try:
            exe_dir = Path(sys.executable).resolve().parent
            candidates.append(exe_dir / "app_icon.ico")
        except OSError:
            pass
        # Dev: repo assets
        candidates.append(Path(__file__).resolve().parents[1] / "assets" / "app_icon.ico")

        for p in candidates:
            try:
                if p.is_file():
                    self.setWindowIcon(QIcon(str(p)))
                    return
            except OSError:
                continue

    def _append_log(self, text: str) -> None:
        self.log_view.appendPlainText(text)

    def _start_collect(self) -> None:
        overrides = self._gather_env_overrides()
        if not overrides["BAND_ID"]:
            QMessageBox.warning(self, "입력 오류", "BAND_ID를 입력하세요.")
            return
        self.log_view.clear()
        self.open_report_btn.setEnabled(False)
        self.last_report_path = ""
        self.status_label.setText("수집 실행 중...")
        self.run_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)

        self.worker = CollectorWorker(overrides)
        self.worker.log.connect(self._append_log)
        self.worker.finished_ok.connect(self._on_finished_ok)
        self.worker.finished_error.connect(self._on_finished_error)
        self.worker.start()

    def _stop_collect(self) -> None:
        if self.worker and self.worker.isRunning():
            self.worker.requestInterruption()
            self._append_log("중지 요청을 보냈습니다. 현재 단계가 끝나면 중지됩니다.")
            self.status_label.setText("중지 요청됨...")

    def _on_finished_ok(self, report_path: str) -> None:
        self.last_report_path = report_path
        self.status_label.setText(f"완료: {report_path}")
        self._append_log(f"완료: {report_path}")
        self.run_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self.open_report_btn.setEnabled(True)
        try:
            os.startfile(report_path)
            self._append_log("엑셀 파일을 자동으로 열었습니다.")
        except Exception as exc:  # noqa: BLE001
            self._append_log(f"엑셀 자동 열기 실패: {exc}")

    def _on_finished_error(self, message: str) -> None:
        self.status_label.setText("실행 실패")
        self._append_log(message)
        self.run_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)

    def _open_report_dir(self) -> None:
        if not self.last_report_path:
            return
        report = Path(self.last_report_path)
        folder = report.parent if report.parent.exists() else Path("output")
        os.startfile(str(folder))


def main() -> None:
    apply_runtime_env()
    app = QApplication(sys.argv)
    win = MainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
