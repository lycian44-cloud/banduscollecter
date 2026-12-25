from __future__ import annotations

import html
from datetime import datetime, timedelta, timezone

from PyQt6.QtCore import QThread, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTextBrowser,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from src.i18n import t
from src.qna.admin_access import (
    load_admin_private_key,
    require_admin_private_key,
    save_admin_private_key,
)
from src.qna.board import (
    ADMIN_MISSING_BODY,
    add_answer,
    create_post,
    delete_answer,
    delete_post,
    fetch_admin_posts,
    fetch_posts,
    unlock_answer,
    unlock_post,
    update_answer,
    update_post,
)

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

    def __init__(self, admin_pem: str = "", parent=None) -> None:
        super().__init__(parent)
        self._admin_pem = admin_pem

    def run(self) -> None:
        try:
            if self._admin_pem:
                self.loaded.emit(fetch_admin_posts(self._admin_pem))
            else:
                self.loaded.emit(fetch_posts())
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))


class _ActionWorker(QThread):
    done = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, action) -> None:
        super().__init__()
        self._action = action

    def run(self) -> None:
        try:
            self.done.emit(self._action())
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))


class QnaBoardDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(t("dialog.qna_title"))
        self.resize(980, 700)
        self._posts: list[dict] = []
        self._selected_id = ""
        self._opened: dict | None = None
        self._editing_post = False
        self._admin_pem = ""
        self._load_worker: _LoadWorker | None = None
        self._action_worker: _ActionWorker | None = None

        root = QVBoxLayout(self)
        top = QHBoxLayout()
        self.status = QLabel(t("qna.loading"))
        self.status.setWordWrap(True)
        self.refresh_btn = QPushButton(t("qna.refresh"))
        self.admin_btn = QPushButton(t("qna.admin_view"))
        self.write_btn = QPushButton(t("qna.write"))
        top.addWidget(self.status, 1)
        top.addWidget(self.admin_btn)
        top.addWidget(self.refresh_btn)
        top.addWidget(self.write_btn)
        root.addLayout(top)

        self.pages = QStackedWidget()
        self.pages.addWidget(self._build_list_page())
        self.pages.addWidget(self._build_form_page())
        self.pages.addWidget(self._build_detail_page())
        root.addWidget(self.pages, 1)

        self.refresh_btn.clicked.connect(self.reload)
        self.admin_btn.clicked.connect(self._toggle_admin_view)
        self.write_btn.clicked.connect(self._show_write)
        self.reload()

    def _build_list_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            [t("qna.col_no"), t("qna.col_title"), t("qna.col_author"), t("qna.col_date"), t("qna.col_replies")]
        )
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.table.cellDoubleClicked.connect(self._open_row)
        layout.addWidget(self.table, 1)
        buttons = QHBoxLayout()
        self.open_btn = QPushButton(t("qna.open"))
        buttons.addStretch(1)
        buttons.addWidget(self.open_btn)
        layout.addLayout(buttons)
        self.open_btn.clicked.connect(self._open_selected)
        return page

    def _build_form_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        self.form_title = QLabel(t("qna.write"))
        layout.addWidget(self.form_title)
        form = QFormLayout()
        self.name_edit = QLineEdit()
        self.name_edit.setMaxLength(16)
        self.password_edit = QLineEdit()
        self.password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.password_edit.setMaxLength(32)
        self.password2_edit = QLineEdit()
        self.password2_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.password2_edit.setMaxLength(32)
        self.title_edit = QLineEdit()
        self.title_edit.setMaxLength(80)
        self.public_radio = QRadioButton(t("qna.public"))
        self.private_radio = QRadioButton(t("qna.private"))
        self.public_radio.setChecked(True)
        self.visibility_group = QButtonGroup(self)
        self.visibility_group.addButton(self.public_radio)
        self.visibility_group.addButton(self.private_radio)
        visibility = QHBoxLayout()
        visibility.addWidget(self.public_radio)
        visibility.addWidget(self.private_radio)
        visibility.addStretch(1)
        self.body_edit = QTextEdit()
        form.addRow(t("qna.name"), self.name_edit)
        form.addRow(t("qna.password"), self.password_edit)
        form.addRow(t("qna.password_confirm"), self.password2_edit)
        form.addRow(t("qna.title"), self.title_edit)
        form.addRow(t("qna.visibility"), visibility)
        form.addRow(t("qna.body"), self.body_edit)
        layout.addLayout(form, 1)
        buttons = QHBoxLayout()
        self.form_back_btn = QPushButton(t("qna.back_list"))
        self.save_btn = QPushButton(t("qna.submit_post"))
        buttons.addWidget(self.form_back_btn)
        buttons.addStretch(1)
        buttons.addWidget(self.save_btn)
        layout.addLayout(buttons)
        self.form_back_btn.clicked.connect(self._show_list)
        self.save_btn.clicked.connect(self._submit_form)
        return page

    def _build_detail_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        self.detail = QTextBrowser()
        layout.addWidget(self.detail, 2)
        buttons = QHBoxLayout()
        self.detail_back_btn = QPushButton(t("qna.back_list"))
        self.edit_btn = QPushButton(t("qna.edit"))
        self.delete_btn = QPushButton(t("qna.delete"))
        buttons.addWidget(self.detail_back_btn)
        buttons.addStretch(1)
        buttons.addWidget(self.edit_btn)
        buttons.addWidget(self.delete_btn)
        layout.addLayout(buttons)

        reply_form = QFormLayout()
        self.reply_name = QLineEdit()
        self.reply_name.setMaxLength(16)
        self.reply_password = QLineEdit()
        self.reply_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.reply_password.setMaxLength(32)
        self.reply_public = QRadioButton(t("qna.public"))
        self.reply_private = QRadioButton(t("qna.private"))
        self.reply_public.setChecked(True)
        reply_visibility = QHBoxLayout()
        reply_visibility.addWidget(self.reply_public)
        reply_visibility.addWidget(self.reply_private)
        reply_visibility.addStretch(1)
        self.reply_body = QTextEdit()
        self.reply_body.setMaximumHeight(110)
        reply_form.addRow(t("qna.name"), self.reply_name)
        reply_form.addRow(t("qna.password"), self.reply_password)
        reply_form.addRow(t("qna.visibility"), reply_visibility)
        reply_form.addRow(t("qna.reply"), self.reply_body)
        layout.addLayout(reply_form)
        reply_buttons = QHBoxLayout()
        self.reply_btn = QPushButton(t("qna.submit_reply"))
        self.reply_edit_btn = QPushButton(t("qna.edit_reply"))
        self.reply_delete_btn = QPushButton(t("qna.delete_reply"))
        self.reply_unlock_btn = QPushButton(t("qna.unlock_reply"))
        reply_buttons.addWidget(self.reply_unlock_btn)
        reply_buttons.addWidget(self.reply_edit_btn)
        reply_buttons.addWidget(self.reply_delete_btn)
        reply_buttons.addStretch(1)
        reply_buttons.addWidget(self.reply_btn)
        layout.addLayout(reply_buttons)

        self.detail_back_btn.clicked.connect(self._show_list)
        self.edit_btn.clicked.connect(self._edit_current)
        self.delete_btn.clicked.connect(self._delete_current)
        self.reply_btn.clicked.connect(self._submit_reply)
        self.reply_unlock_btn.clicked.connect(self._unlock_reply)
        self.reply_edit_btn.clicked.connect(self._edit_reply)
        self.reply_delete_btn.clicked.connect(self._delete_reply)
        return page

    def _toggle_admin_view(self) -> None:
        if self._admin_pem:
            self._admin_pem = ""
            self.admin_btn.setText(t("qna.admin_view"))
            self._opened = None
            self._show_list()
            self.reload()
            return
        pem = load_admin_private_key()
        if not pem:
            pem = self._ask_admin_key()
            if not pem:
                return
        try:
            self._admin_pem = require_admin_private_key(pem)
        except ValueError:
            self.status.setText(t("qna.admin_key_bad"))
            return
        self.admin_btn.setText(t("qna.admin_view_off"))
        self._opened = None
        self._show_list()
        self.reload()

    def _ask_admin_key(self) -> str:
        choice = QMessageBox(self)
        choice.setWindowTitle(t("qna.admin_key_title"))
        choice.setText(t("qna.admin_key_prompt"))
        file_btn = choice.addButton(t("qna.admin_key_file"), QMessageBox.ButtonRole.AcceptRole)
        paste_btn = choice.addButton(t("qna.admin_key_paste"), QMessageBox.ButtonRole.ActionRole)
        choice.addButton(QMessageBox.StandardButton.Cancel)
        choice.exec()
        clicked = choice.clickedButton()
        pem = ""
        if clicked is file_btn:
            path, _selected = QFileDialog.getOpenFileName(self, t("qna.admin_key_file"), "", "PEM (*.pem);;All files (*)")
            if not path:
                return ""
            try:
                pem = open(path, encoding="utf-8").read()
            except OSError as exc:
                self.status.setText(t("qna.failed", error=str(exc)))
                return ""
        elif clicked is paste_btn:
            text, ok = QInputDialog.getMultiLineText(self, t("qna.admin_key_title"), t("qna.admin_key_prompt"))
            if not ok:
                return ""
            pem = text
        else:
            return ""
        try:
            pem = require_admin_private_key(pem)
        except ValueError:
            self.status.setText(t("qna.admin_key_bad"))
            return ""
        if QMessageBox.question(self, t("qna.admin_key_title"), t("qna.admin_key_save")) == QMessageBox.StandardButton.Yes:
            try:
                save_admin_private_key(pem)
            except (OSError, ValueError) as exc:
                self.status.setText(t("qna.failed", error=str(exc)))
        return pem

    def reload(self) -> None:
        if self._load_worker is not None and self._load_worker.isRunning():
            return
        self.status.setText(t("qna.loading"))
        self.refresh_btn.setEnabled(False)
        worker = _LoadWorker(self._admin_pem, self)
        self._load_worker = worker
        worker.loaded.connect(self._on_loaded)
        worker.failed.connect(self._on_load_failed)
        worker.start()

    def _on_loaded(self, posts: object) -> None:
        self.refresh_btn.setEnabled(True)
        self._load_worker = None
        self._posts = list(posts) if isinstance(posts, list) else []
        self._render_table()
        if self._admin_pem:
            self.status.setText(t("qna.admin_on"))
        else:
            self.status.setText(t("qna.count", count=len(self._posts)))

    def _on_load_failed(self, error: str) -> None:
        self.refresh_btn.setEnabled(True)
        self._load_worker = None
        self.status.setText(t("qna.failed", error=error))
        self.status.setToolTip(self.status.text())

    def _render_table(self) -> None:
        self.table.setRowCount(len(self._posts))
        total = len(self._posts)
        for row, post in enumerate(self._posts):
            number = str(total - row)
            title = str(post.get("title") or "")
            if post.get("private"):
                title = f"🔒 {title}"
            values = [
                number,
                title,
                str(post.get("name") or ""),
                _format_ts(post.get("ts")),
                str(len(post.get("answers") or [])),
            ]
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setData(Qt.ItemDataRole.UserRole, post.get("id"))
                if column != 1:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(row, column, item)

    def _selected_post(self) -> dict | None:
        row = self.table.currentRow()
        if row < 0 or row >= len(self._posts):
            return None
        return self._posts[row]

    def _open_row(self, row: int, _column: int) -> None:
        self.table.selectRow(row)
        self._open_selected()

    def _open_selected(self) -> None:
        post = self._selected_post()
        if post is None:
            self.status.setText(t("qna.need_select"))
            return
        self._selected_id = str(post.get("id") or "")
        if post.get("locked") and post.get("body") == ADMIN_MISSING_BODY:
            self.status.setText(t("qna.admin_missing"))
            return
        if post.get("locked"):
            password = self._ask_password(t("qna.unlock_post"))
            if password is None:
                return
            self._run(lambda: unlock_post(self._selected_id, password), self._on_unlocked_post)
            return
        self._opened = post
        self._render_detail()
        self.pages.setCurrentIndex(2)

    def _on_unlocked_post(self, result: object) -> None:
        post = result.get("post") if isinstance(result, dict) else None
        if not isinstance(post, dict):
            self.status.setText(t("qna.failed", error=t("qna.unlock_failed")))
            return
        self._opened = post
        self._replace_post(post)
        self._render_detail()
        self.pages.setCurrentIndex(2)
        self.status.setText(t("qna.unlocked"))

    def _replace_post(self, post: dict) -> None:
        post_id = str(post.get("id") or "")
        for index, current in enumerate(self._posts):
            if str(current.get("id") or "") == post_id:
                self._posts[index] = post
                break
        self._render_table()

    def _render_detail(self) -> None:
        post = self._opened or {}
        parts = [
            f"<h2>{html.escape(str(post.get('title') or ''))}</h2>",
            "<p><b>{name}</b> · {when} · {visibility}</p>".format(
                name=html.escape(str(post.get("name") or "")),
                when=html.escape(_format_ts(post.get("ts"))),
                visibility=html.escape(t("qna.private") if post.get("private") else t("qna.public")),
            ),
            f"<p>{html.escape(str(post.get('body') or '')).replace(chr(10), '<br>')}</p>",
            f"<h3>{html.escape(t('qna.replies', count=len(post.get('answers') or [])))}</h3>",
        ]
        answers = post.get("answers") or []
        if not answers:
            parts.append(f"<p>{html.escape(t('qna.no_answers'))}</p>")
        for index, answer in enumerate(answers, start=1):
            mark = "🔒 " if answer.get("private") else ""
            parts.append(
                "<p><b>{n}. {mark}{name}</b> · {when}<br>{body}</p>".format(
                    n=index,
                    mark=mark,
                    name=html.escape(str(answer.get("name") or "")),
                    when=html.escape(_format_ts(answer.get("ts"))),
                    body=html.escape(str(answer.get("body") or "")).replace("\n", "<br>"),
                )
            )
        self.detail.setHtml("".join(parts))

    def _show_list(self) -> None:
        self.pages.setCurrentIndex(0)
        self._editing_post = False

    def _show_write(self) -> None:
        self._editing_post = False
        self.form_title.setText(t("qna.write"))
        self.save_btn.setText(t("qna.submit_post"))
        self.name_edit.setEnabled(True)
        self.password_edit.clear()
        self.password2_edit.clear()
        self.password_edit.setEnabled(True)
        self.password2_edit.setEnabled(True)
        self.title_edit.clear()
        self.body_edit.clear()
        self.public_radio.setChecked(True)
        self.pages.setCurrentIndex(1)

    def _ask_password(self, title: str) -> str | None:
        text, ok = QInputDialog.getText(self, title, t("qna.password"), QLineEdit.EchoMode.Password)
        if not ok:
            return None
        return text

    def _ask_reply_number(self) -> dict | None:
        answers = (self._opened or {}).get("answers") or []
        if not answers:
            self.status.setText(t("qna.no_answers"))
            return None
        number, ok = QInputDialog.getInt(self, t("qna.reply"), t("qna.reply_number"), 1, 1, len(answers))
        if not ok:
            return None
        return answers[number - 1]

    def _busy(self) -> bool:
        return self._action_worker is not None and self._action_worker.isRunning()

    def _run(self, action, on_done) -> None:
        if self._busy():
            return
        self.status.setText(t("qna.saving"))
        worker = _ActionWorker(action)
        self._action_worker = worker
        worker.done.connect(on_done)
        worker.failed.connect(self._on_action_failed)
        worker.start()

    def _submit_form(self) -> None:
        if self._editing_post:
            self._run(
                lambda: update_post(
                    self._selected_id,
                    self.password_edit.text(),
                    self.title_edit.text(),
                    self.body_edit.toPlainText(),
                    private=self.private_radio.isChecked(),
                ),
                self._on_post_saved,
            )
            return
        if self.password_edit.text() != self.password2_edit.text():
            self.status.setText(t("qna.password_mismatch"))
            return
        self._run(
            lambda: create_post(
                self.name_edit.text(),
                self.title_edit.text(),
                self.body_edit.toPlainText(),
                self.password_edit.text(),
                private=self.private_radio.isChecked(),
            ),
            self._on_post_saved,
        )

    def _on_post_saved(self, result: object) -> None:
        self._action_worker = None
        if isinstance(result, dict) and isinstance(result.get("posts"), list):
            self._posts = result["posts"]
            self._render_table()
        post = result.get("post") if isinstance(result, dict) else None
        if isinstance(post, dict):
            self._selected_id = str(post.get("id") or "")
            self._opened = post
            self._replace_post(post)
            self._render_detail()
            self.pages.setCurrentIndex(2)
        if self._editing_post:
            self.status.setText(t("qna.saved_edit"))
        else:
            self.status.setText(t("qna.saved_post"))
        self._editing_post = False

    def _edit_current(self) -> None:
        post = self._opened
        if not post:
            return
        if not post.get("has_password"):
            self.status.setText(t("qna.legacy_locked"))
            return
        password = self._ask_password(t("qna.edit"))
        if password is None:
            return

        def after_unlock(result: object) -> None:
            opened = result.get("post") if isinstance(result, dict) else None
            if not isinstance(opened, dict):
                self.status.setText(t("qna.unlock_failed"))
                return
            self._opened = opened
            self._editing_post = True
            self.form_title.setText(t("qna.edit"))
            self.save_btn.setText(t("qna.save_edit"))
            self.name_edit.setText(str(opened.get("name") or ""))
            self.name_edit.setEnabled(False)
            self.password_edit.setText(password)
            self.password2_edit.setText(password)
            self.password_edit.setEnabled(False)
            self.password2_edit.setEnabled(False)
            self.title_edit.setText(str(opened.get("title") or ""))
            self.body_edit.setPlainText(str(opened.get("body") or ""))
            self.private_radio.setChecked(bool(opened.get("private")))
            self.public_radio.setChecked(not bool(opened.get("private")))
            self.pages.setCurrentIndex(1)
            self.status.setText(t("qna.editing"))

        if post.get("private") and post.get("locked"):
            self._run(lambda: unlock_post(self._selected_id, password), after_unlock)
            return
        # Public posts still need the password checked before editing.
        self._run(lambda: unlock_post(self._selected_id, password), after_unlock)

    def _delete_current(self) -> None:
        post = self._opened
        if not post:
            return
        if not post.get("has_password"):
            self.status.setText(t("qna.legacy_locked"))
            return
        password = self._ask_password(t("qna.delete"))
        if password is None:
            return
        if QMessageBox.question(self, t("qna.delete"), t("qna.delete_confirm")) != QMessageBox.StandardButton.Yes:
            return
        self._run(lambda: delete_post(self._selected_id, password), self._on_deleted)

    def _on_deleted(self, result: object) -> None:
        self._action_worker = None
        if isinstance(result, dict) and isinstance(result.get("posts"), list):
            self._posts = result["posts"]
            self._render_table()
        self._opened = None
        self._selected_id = ""
        self._show_list()
        self.status.setText(t("qna.deleted"))

    def _submit_reply(self) -> None:
        if not self._selected_id:
            self.status.setText(t("qna.need_select"))
            return
        self._run(
            lambda: add_answer(
                self._selected_id,
                self.reply_name.text(),
                self.reply_body.toPlainText(),
                self.reply_password.text(),
                private=self.reply_private.isChecked(),
            ),
            self._on_reply_saved,
        )

    def _on_reply_saved(self, result: object) -> None:
        self._action_worker = None
        self.reply_body.clear()
        self.reply_password.clear()
        self.reply_public.setChecked(True)
        if self._admin_pem:
            self.reload()
        else:
            self._apply_post_result(result)
        self.status.setText(t("qna.saved_reply"))

    def _apply_post_result(self, result: object) -> None:
        if isinstance(result, dict) and isinstance(result.get("posts"), list):
            self._posts = result["posts"]
        post = result.get("post") if isinstance(result, dict) else None
        if isinstance(post, dict):
            # Keep an already opened private post body if the list payload locked it again.
            if self._opened and self._opened.get("private") and not self._opened.get("locked") and post.get("locked"):
                post = dict(post)
                post["title"] = self._opened.get("title")
                post["body"] = self._opened.get("body")
                post["locked"] = False
            self._opened = post
            self._replace_post(post)
            self._render_detail()

    def _unlock_reply(self) -> None:
        answer = self._ask_reply_number()
        if answer is None:
            return
        if answer.get("locked") and answer.get("body") == ADMIN_MISSING_BODY and self._admin_pem:
            self.status.setText(t("qna.admin_missing"))
            return
        if not answer.get("locked"):
            self.status.setText(t("qna.reply_already_open"))
            return
        password = self._ask_password(t("qna.unlock_reply"))
        if password is None:
            return
        answer_id = str(answer.get("id") or "")
        self._run(lambda: unlock_answer(self._selected_id, answer_id, password), self._on_reply_unlocked)

    def _on_reply_unlocked(self, result: object) -> None:
        self._action_worker = None
        answer = result.get("answer") if isinstance(result, dict) else None
        if not isinstance(answer, dict) or not self._opened:
            self.status.setText(t("qna.unlock_failed"))
            return
        answers = []
        for current in self._opened.get("answers") or []:
            answers.append(answer if current.get("id") == answer.get("id") else current)
        self._opened["answers"] = answers
        self._render_detail()
        self.status.setText(t("qna.unlocked"))

    def _edit_reply(self) -> None:
        answer = self._ask_reply_number()
        if answer is None:
            return
        if not answer.get("has_password"):
            self.status.setText(t("qna.legacy_locked"))
            return
        if answer.get("locked"):
            self.status.setText(t("qna.unlock_reply_first"))
            return
        password = self._ask_password(t("qna.edit_reply"))
        if password is None:
            return
        body, ok = QInputDialog.getMultiLineText(self, t("qna.edit_reply"), t("qna.reply"), str(answer.get("body") or ""))
        if not ok:
            return
        private = QMessageBox.question(self, t("qna.edit_reply"), t("qna.keep_private")) == QMessageBox.StandardButton.Yes
        answer_id = str(answer.get("id") or "")
        self._run(
            lambda: update_answer(self._selected_id, answer_id, password, body, private=private),
            self._on_reply_saved,
        )

    def _delete_reply(self) -> None:
        answer = self._ask_reply_number()
        if answer is None:
            return
        if not answer.get("has_password"):
            self.status.setText(t("qna.legacy_locked"))
            return
        password = self._ask_password(t("qna.delete_reply"))
        if password is None:
            return
        answer_id = str(answer.get("id") or "")
        self._run(lambda: delete_answer(self._selected_id, answer_id, password), self._on_reply_saved)

    def _on_action_failed(self, error: str) -> None:
        self._action_worker = None
        self.status.setText(t("qna.failed", error=error))
        self.status.setToolTip(self.status.text())
