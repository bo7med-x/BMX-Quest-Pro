"""Plain-language error popups."""
import sys
import threading

from core.friendly import code_key
from ui.animdialog import ConfirmDialog
from ui.i18n import t
from ui.theme import YELLOW


def explain(reason) -> str:
    if not reason:
        return t("err_unknown")
    status, kind = reason
    text = t(kind or code_key(status))
    return text if status == 599 else f"{text} ({t('err_code')} {status})"


def show_problems(win, lines):
    body = "\n\n".join(f"• {x}" for x in list(dict.fromkeys(lines))[:5])
    dlg = ConfirmDialog(win, t("pb_title"), body, t("pb_ok"), icon="alert",
                        color=YELLOW, width=560, fit=True)
    dlg.cancel.hide()
    win._center_dialog(dlg)
    dlg.exec()


def install_crash_popup(win):
    """Unexpected errors are logged as before AND explained on screen."""
    previous, busy = sys.excepthook, []

    def hook(kind, value, tb):
        previous(kind, value, tb)
        if busy or threading.current_thread() is not threading.main_thread():
            return
        busy.append(1)
        try:
            show_problems(win, [t("crash_msg", err=kind.__name__)])
        finally:
            busy.clear()

    sys.excepthook = hook
