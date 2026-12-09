from __future__ import annotations

import asyncio
import threading

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QDialog, QFrame, QHBoxLayout, QListWidget, QListWidgetItem, QVBoxLayout,
)

from core.token_extractor import FoundToken, extract_all, validate_all
from ui.i18n import t
from ui.services import save_verified_account, verify_token
from ui.theme import GOLD, GREEN, RED, YELLOW, glow, mk_btn, mk_label
from ui.widgets import IconBadge, StatusLine


class _Bridge(QObject):
    done = Signal(object, object)     # (result_tuple | None, exception | None)
    progress = Signal(str, str)


class TokenExtractDialog(QDialog):

    def __init__(self, win, bridge):
        super().__init__(win)
        self.win = win
        self.bridge = bridge
        self.added_accounts: list[dict] = []
        self.duplicate_accounts: list[dict] = []
        self._tokens: list[FoundToken] = []
        self._busy = False
        self._stop = threading.Event()

        self._br = _Bridge(self)
        self._br.done.connect(self._on_result)
        self._br.progress.connect(self._set_status)

        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setModal(True)
        self.setFixedSize(660, 580)

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        card = QFrame()
        card.setObjectName("dialogCard")
        glow(card, GOLD, 46, 110)
        root.addWidget(card)

        lay = QVBoxLayout(card)
        lay.setContentsMargins(24, 20, 24, 18)
        lay.setSpacing(10)

        head = QHBoxLayout()
        head.setSpacing(12)
        head.addWidget(IconBadge("key", GOLD, 38, 19))
        col = QVBoxLayout()
        col.setSpacing(0)
        col.addWidget(mk_label(t("ext_title"), "h2"))
        col.addWidget(mk_label(t("ext_sub"), "muted", wrap=True))
        head.addLayout(col, 1)
        lay.addLayout(head)

        self.status = StatusLine()
        lay.addWidget(self.status)

        self.list = QListWidget()
        self.list.setObjectName("extList")
        lay.addWidget(self.list, 1)

        btns = QHBoxLayout()
        btns.setSpacing(10)
        self.summary = mk_label("", "muted")
        btns.addWidget(self.summary, 1)
        self.b_cancel = mk_btn(t("cancel"), "ghost", self._cancel, icon="x", size=15)
        self.b_add = mk_btn(t("ext_add"), "primary", self._add_selected,
                            icon="check", size=16)
        self.b_add.setEnabled(False)
        btns.addWidget(self.b_cancel)
        btns.addWidget(self.b_add)
        lay.addLayout(btns)

        QTimer.singleShot(0, self._start)

    # ── Scan ────────────────────────────────────────────────
    def _start(self):
        self._busy = True
        self._set_status(t("ext_scanning"), "info")

        def worker():
            try:
                found = extract_all(progress_cb=self._on_progress_threaded)
                result, exc = ("extracted", found), None
            except Exception as e:
                result, exc = None, e
            try:
                self._br.done.emit(result, exc)
            except RuntimeError:
                pass

        threading.Thread(target=worker, daemon=True).start()

    def _on_progress_threaded(self, stage: str, cur: int, total: int, detail: str):
        if stage == "extract" and total == 0:
            msg = t("ext_scanning_source", name=detail) if detail else t("ext_scanning")
        else:
            msg = t("ext_scan_done", n=cur)
        self._br.progress.emit(msg, "info")

    # ── Validate ────────────────────────────────────────────
    def _validate(self):
        if not self._tokens:
            self._busy = False
            self._set_status(t("ext_none_found"), "warn")
            return
        self._set_status(t("ext_validating", n=len(self._tokens)), "info")

        async def runner():
            await validate_all(
                self._tokens, verify_token,
                progress_cb=self._on_progress_async,
                should_stop=self._stop.is_set,
            )
            return ("validated", self._tokens)

        self.bridge.submit(runner(), lambda res, exc: self._br.done.emit(res, exc))

    def _on_progress_async(self, stage: str, cur: int, total: int, detail: str):
        msg = t("ext_validating_progress", cur=cur, total=total)
        self._br.progress.emit(msg, "info")

    # ── Add ─────────────────────────────────────────────────
    def _add_selected(self):
        selected: list[FoundToken] = []
        seen_tokens: set[str] = set()
        for i in range(self.list.count()):
            it = self.list.item(i)
            if it.checkState() != Qt.Checked:
                continue
            idx = it.data(Qt.UserRole)
            if idx is None or not (0 <= idx < len(self._tokens)):
                continue
            ft = self._tokens[idx]
            if not ft.valid or ft.token in seen_tokens:
                continue
            seen_tokens.add(ft.token)
            selected.append(ft)

        if not selected:
            self._set_status(t("ext_none_selected"), "warn")
            return

        self._busy = True
        self.b_add.setEnabled(False)
        self.b_cancel.setEnabled(False)
        self._set_status(t("ext_adding", n=len(selected)), "info")

        async def runner():
            added: list[dict] = []
            duplicates: list[dict] = []
            failed = 0
            for ft in selected:
                if self._stop.is_set():
                    break
                try:
                    status, payload = await save_verified_account(
                        ft.user_id, ft.username or "user", ft.avatar, ft.token)
                    if status == "ok" and isinstance(payload, dict):
                        added.append(payload)
                    elif status == "duplicate" and isinstance(payload, dict):
                        duplicates.append(payload)
                    else:
                        failed += 1
                except Exception:
                    failed += 1
            return ("added", {"added": added, "duplicates": duplicates, "failed": failed})

        self.bridge.submit(runner(), lambda res, exc: self._br.done.emit(res, exc))

    # ── Async result dispatcher ─────────────────────────────
    def _on_result(self, result, exc):
        if exc:
            self._busy = False
            self._set_status(f"{t('err_unknown')}: {exc}", "err")
            self.b_cancel.setEnabled(True)
            return
        if not result:
            return
        stage, data = result
        if stage == "extracted":
            self._tokens = data
            self._render()
            self._validate()
        elif stage == "validated":
            self._render()
            self._busy = False
            valid = sum(1 for t in self._tokens if t.valid)
            if valid:
                self._set_status(t("ext_found_n", n=valid), "ok")
                self.b_add.setEnabled(True)
            else:
                self._set_status(t("ext_none_valid"), "warn")
        elif stage == "added":
            self.added_accounts = data["added"]
            self.duplicate_accounts = data.get("duplicates", [])
            if self.added_accounts or self.duplicate_accounts:
                self.accept()
            else:
                self._busy = False
                self.b_add.setEnabled(True)
                self.b_cancel.setEnabled(True)
                self._set_status(t("ext_add_failed"), "err")

    # ── UI ──────────────────────────────────────────────────
    def _render(self):
        self.list.clear()
        for i, ft in enumerate(self._tokens):
            if not ft.valid:
                continue
            name = ft.username or t("ext_unknown_user")
            text = f"  {ft.source} — {name}"
            if ft.user_id:
                text += f"   (ID: {ft.user_id})"
            it = QListWidgetItem(text)
            it.setData(Qt.UserRole, i)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked)
            self.list.addItem(it)
        valid = sum(1 for t in self._tokens if t.valid)
        self.summary.setText(t("ext_summary", valid=valid))

    def _set_status(self, msg: str, tone: str):
        self.status.set(msg, tone)

    def _cancel(self):
        self._stop.set()
        self.reject()

    def reject(self):
        if self._busy and not self.b_cancel.isEnabled():
            return
        self._stop.set()
        super().reject()