# locales.py

DEFAULT_LANG = "ar"

STRINGS = {
    "ar": {
        "status_fetching_achievements": "بنجيب كويستات الإنجازات...",
        "status_fetching": "بنجيب الكويستات...",
        "status_gateway": "بنتصل بـ Discord Gateway...",
        "status_fetching_play": "بنجيب كويستات اللعب...",
        "status_playing": "بيلعب {name}...",
        "status_cancelled": "اتلغى.",
        "status_found_play": "لقينا {n} كويست لعب",
        "status_cooldown": "فترة أمان ضد الحظر — الكويست الجاي بعد {time}",
    },
    "en": {
        "status_fetching_achievements": "Fetching your achievement quests...",
        "status_fetching": "Fetching your quests...",
        "status_gateway": "Connecting to Discord Gateway...",
        "status_fetching_play": "Fetching your play quests...",
        "status_playing": "Playing {name}...",
        "status_cancelled": "Cancelled.",
        "status_found_play": "Found {n} play quest(s)",
        "status_cooldown": "Anti-ban cooldown — next quest in {time}",
    },
}


def t(key: str, lang: str = DEFAULT_LANG, **kwargs) -> str:
    if lang not in STRINGS:
        lang = DEFAULT_LANG
    text = STRINGS[lang].get(key)
    if text is None:
        text = STRINGS["en"].get(key, key)
    try:
        return text.format(**kwargs)
    except Exception:
        return text
