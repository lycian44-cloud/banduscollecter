from __future__ import annotations

import logging
import os
import sys
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from PyQt6.QtCore import QDate, QThread, pyqtSignal
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QPlainTextEdit,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from src.collect_pipeline import run_collect
from src.config import load_config
from src.main import setup_logger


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


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        load_dotenv()
        self.worker: CollectorWorker | None = None
        self.last_report_path: str = ""
        self._init_ui()
        self._load_defaults()

    def _init_ui(self) -> None:
        self.setWindowTitle("Band 수집기 (PyQt6)")
        self.resize(920, 700)

        root = QWidget()
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)

        form = QFormLayout()
        self.band_id_edit = QLineEdit()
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

        form.addRow("BAND_ID", self.band_id_edit)
        form.addRow("START_DATE", self.start_date_edit)
        form.addRow("END_DATE", self.end_date_edit)
        form.addRow("", self.end_date_latest_checkbox)
        form.addRow("KEYWORDS(쉼표)", self.keywords_edit)
        form.addRow("AUTHORS(쉼표)", self.authors_edit)
        form.addRow("", self.post_id_decrement_checkbox)
        form.addRow("POST_ID_DECREMENT_CONSECUTIVE_FAIL", self.dec_fail_spin)
        form.addRow("", self.dec_max_auto)
        form.addRow("POST_ID_DECREMENT_MAX_ATTEMPTS", self.dec_max_spin)
        form.addRow("", self.dec_time_auto)
        form.addRow("POST_ID_DECREMENT_TIME_BUDGET_SECONDS", self.dec_time_spin)

        form.addRow("", self.auto_limits_checkbox)
        form.addRow("AVG_POSTS_PER_DAY", self.avg_posts_spin)
        form.addRow("", self.collect_until_checkbox)
        form.addRow(self.max_posts_label, self.max_posts_spin)
        form.addRow(self.max_recent_label, self.max_recent_spin)
        form.addRow("BROWSER_COLLECT_MODE", self.collect_mode_combo)
        form.addRow("SESSION_MODE", self.session_mode_combo)
        layout.addLayout(form)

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

    def _load_defaults(self) -> None:
        self.band_id_edit.setText(os.getenv("BAND_ID", ""))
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
        base = {
            "BAND_ID": self.band_id_edit.text().strip(),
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
    app = QApplication(sys.argv)
    win = MainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
