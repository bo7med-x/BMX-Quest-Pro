"""Warning dialogs for the anti-ban safety features (bilingual via ui.i18n)."""
from core.orbs import fmt_orbs
from core.safety import COMPLETION_SPACING, ORBS_WARN_THRESHOLD, QUEST_START_DELAY
from ui.animdialog import ConfirmDialog
from ui.i18n import t
from ui.theme import RED, YELLOW


def _center(win, dlg):
    try:
        win._center_dialog(dlg)
    except Exception:
        pass


def confirm_disable_delays(win) -> bool:
    """Risky-override gate: True only if the user explicitly accepts the risk."""
    dlg = ConfirmDialog(
        win, t("sf_off_title"),
        t("sf_off_body", delay=QUEST_START_DELAY // 60, gap=COMPLETION_SPACING // 60),
        t("sf_off_confirm"), icon="alert", color=RED, width=540, fit=True)
    _center(win, dlg)
    return bool(dlg.exec())


def confirm_orbs_hoarding(win, balance: int) -> bool:
    """High-balance warning: True only if the user chooses to continue anyway."""
    dlg = ConfirmDialog(
        win, t("ob_warn_title", n=fmt_orbs(balance)),
        t("ob_warn_body", n=fmt_orbs(balance), limit=fmt_orbs(ORBS_WARN_THRESHOLD)),
        t("ob_warn_confirm"), icon="alert", color=YELLOW, width=560, fit=True)
    _center(win, dlg)
    return bool(dlg.exec())


def confirm_shorter_delay(win, minutes: int) -> bool:
    dlg = ConfirmDialog(win, t("sp_warn_title"), t("sp_warn_body", n=minutes),
                        t("sp_warn_ok"), icon="alert", color=YELLOW, width=520, fit=True)
    _center(win, dlg)
    return bool(dlg.exec())
