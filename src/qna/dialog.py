from __future__ import annotations

import html
from datetime import datetime, timedelta, timezone

from PyQt6.QtCore import QThread, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSplitter,
    QTextBrowser,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from src.i18n import t
from src.qna.board import add_answer, create_post, fetch_posts

_SEOUL = timezone(timedelta(hours=9))


def _format_ts(value: object) -> str:
    try:
        ts = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return ""
    if ts <= 0:
        return ""
    return datetime.fromtimestamp(ts, tz=_SEOUL).strftime("%Y-%m-%d %H:%M")


class _LoadWorker(QThread):
    loaded = pyqtSignal(object)
    failed = pyqtSignal(str)

    def run(self) -> None:
        try:
            self.loaded.emit(fetch_posts())
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))


class _SaveWorker(QThread):
    saved = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, kind: str, payload: dict[str, str]) -> None:
        super().__init__()
        self.kind = kind
        self.payload = payload

    def run(self) -> None:
        try:
            if self.kind == "question":
                result = create_post(self.payload["name"], self.payload["title"], self.payload["body"])
            else:
                result = add_answer(self.payload["post_id"], self.payload["name"], self.payload["body"])
            self.saved.emit(result)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))


class QnaBoardDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(t("dialog.qna_title"))
        self.resize(960, 680)
        self._posts: list[dict] = []
        self._selected_id = ""
        self._load_worker: _LoadWorker | None = None
        self._save_worker: _SaveWorker | None = None

        root = QVBoxLayout(self)
        top = QHBoxLayout()
        self.status = QLabel(t("qna.loading"))
        self.status.setWordWrap(True)
        self.refresh_btn = QPushButton(t("qna.refresh"))
        top.addWidget(self.status, 1)
        top.addWidget(self.refresh_btn, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(top)

        splitter = QSplitter()
        self.list_widget = QListWidget()
        self.list_widget.setWordWrap(True)
        self.list_widget.setMinimumWidth(340)
        splitter.addWidget(self.list_widget)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        self.detail = QTextBrowser()
        right_layout.addWidget(self.detail, 2)

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText(t("qna.name"))
        self.name_edit.setMaxLength(16)
        self.title_edit = QLineEdit()
        self.title_edit.setPlaceholderText(t("qna.title"))
        self.title_edit.setMaxLength(80)
        self.body_edit = QTextEdit()
        self.body_edit.setPlaceholderText(t("qna.body"))
        self.ask_btn = QPushButton(t("qna.submit_question"))
        right_layout.addWidget(QLabel(t("qna.new")))
        right_layout.addWidget(self.name_edit)
        right_layout.addWidget(self.title_edit)
        right_layout.addWidget(self.body_edit, 1)
        right_layout.addWidget(self.ask_btn)

        self.answer_edit = QTextEdit()
        self.answer_edit.setPlaceholderText(t("qna.answer"))
        self.answer_btn = QPushButton(t("qna.submit_answer"))
        right_layout.addWidget(self.answer_edit, 1)
        right_layout.addWidget(self.answer_btn)
        splitter.addWidget(right)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 2)
        splitter.setSizes([360, 600])
        root.addWidget(splitter, 1)

        self.refresh_btn.clicked.connect(self.reload)
        self.ask_btn.clicked.connect(self._submit_question)
        self.answer_btn.clicked.connect(self._submit_answer)
        self.list_widget.currentItemChanged.connect(self._on_select)
        self.reload()

    def reload(self) -> None:
        if self._load_worker is not None and self._load_worker.isRunning():
            return
        self.status.setText(t("qna.loading"))
        self.refresh_btn.setEnabled(False)
        worker = _LoadWorker(self)
        self._load_worker = worker
        worker.loaded.connect(self._on_loaded)
        worker.failed.connect(self._on_load_failed)
        worker.start()

    def _on_loaded(self, posts: object) -> None:
        self.refresh_btn.setEnabled(True)
        self._load_worker = None
        self._posts = list(posts) if isinstance(posts, list) else []
        self._render_list()
        self.status.setText(t("qna.count", count=len(self._posts)))

    def _on_load_failed(self, error: str) -> None:
        self.refresh_btn.setEnabled(True)
        self._load_worker = None
        self.status.setText(t("qna.failed", error=error))
        self.status.setToolTip(self.status.text())

    def _render_list(self) -> None:
        current = self._selected_id
        self.list_widget.clear()
        if not self._posts:
            self.detail.setHtml(f"<p>{html.escape(t('qna.empty'))}</p>")
            return
        restore_row = 0
        for index, post in enumerate(self._posts):
            answers = post.get("answers") or []
            title = str(post.get("title") or "")
            meta = f"{post.get('name', '')}  ·  {t('qna.answers', count=len(answers))}"
            label = f"{title}\n{meta}"
            item = QListWidgetItem(label)
            item.setToolTip(f"{title}  ·  {meta}")
            item.setData(Qt.ItemDataRole.UserRole, post.get("id"))
            self.list_widget.addItem(item)
            if post.get("id") == current:
                restore_row = index
        self.list_widget.setCurrentRow(restore_row)

    def _on_select(self, current: QListWidgetItem | None, _previous: QListWidgetItem | None) -> None:
        if current is None:
            self._selected_id = ""
            return
        post_id = str(current.data(Qt.ItemDataRole.UserRole) or "")
        self._selected_id = post_id
        post = next((row for row in self._posts if row.get("id") == post_id), None)
        if post is None:
            self.detail.setHtml(f"<p>{html.escape(t('qna.empty'))}</p>")
            return
        parts = [
            f"<h3>{html.escape(str(post.get('title') or ''))}</h3>",
            f"<p><b>{html.escape(str(post.get('name') or ''))}</b> · {html.escape(_format_ts(post.get('ts')))}</p>",
            f"<p>{html.escape(str(post.get('body') or '')).replace(chr(10), '<br>')}</p>",
            f"<h4>{html.escape(t('qna.answers', count=len(post.get('answers') or [])))}</h4>",
        ]
        answers = post.get("answers") or []
        if not answers:
            parts.append(f"<p>{html.escape(t('qna.no_answers'))}</p>")
        for answer in answers:
            parts.append(
                "<p><b>{name}</b> · {when}<br>{body}</p>".format(
                    name=html.escape(str(answer.get("name") or "")),
                    when=html.escape(_format_ts(answer.get("ts"))),
                    body=html.escape(str(answer.get("body") or "")).replace("\n", "<br>"),
                )
            )
        self.detail.setHtml("".join(parts))

    def _busy(self) -> bool:
        return self._save_worker is not None and self._save_worker.isRunning()

    def _submit_question(self) -> None:
        if self._busy():
            return
        self.ask_btn.setEnabled(False)
        self.status.setText(t("qna.saving"))
        worker = _SaveWorker(
            "question",
            {
                "name": self.name_edit.text(),
                "title": self.title_edit.text(),
                "body": self.body_edit.toPlainText(),
            },
        )
        self._save_worker = worker
        worker.saved.connect(self._on_saved_question)
        worker.failed.connect(self._on_save_failed)
        worker.start()

    def _submit_answer(self) -> None:
        if self._busy():
            return
        if not self._selected_id:
            self.status.setText(t("qna.need_select"))
            return
        self.answer_btn.setEnabled(False)
        self.status.setText(t("qna.saving"))
        worker = _SaveWorker(
            "answer",
            {
                "post_id": self._selected_id,
                "name": self.name_edit.text(),
                "body": self.answer_edit.toPlainText(),
            },
        )
        self._save_worker = worker
        worker.saved.connect(self._on_saved_answer)
        worker.failed.connect(self._on_save_failed)
        worker.start()

    def _on_saved_question(self, result: object) -> None:
        self.ask_btn.setEnabled(True)
        self._save_worker = None
        self.title_edit.clear()
        self.body_edit.clear()
        self._apply_save_result(result)
        self.status.setText(t("qna.saved_question"))

    def _on_saved_answer(self, result: object) -> None:
        self.answer_btn.setEnabled(True)
        self._save_worker = None
        self.answer_edit.clear()
        self._apply_save_result(result)
        self.status.setText(t("qna.saved_answer"))

    def _apply_save_result(self, result: object) -> None:
        posts = result.get("posts") if isinstance(result, dict) else None
        if isinstance(posts, list):
            self._posts = posts
            post = result.get("post") if isinstance(result, dict) else None
            if isinstance(post, dict) and post.get("id"):
                self._selected_id = str(post["id"])
            self._render_list()

    def _on_save_failed(self, error: str) -> None:
        self.ask_btn.setEnabled(True)
        self.answer_btn.setEnabled(True)
        self._save_worker = None
        self.status.setText(t("qna.failed", error=error))
        self.status.setToolTip(self.status.text())
