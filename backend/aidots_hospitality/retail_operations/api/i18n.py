import frappe
import json
import urllib.parse
import requests


@frappe.whitelist()
def translate_ui(texts, lang):
    """Translate a batch of English UI strings into `lang`, caching each result
    in Frappe's Translation doctype so every string is fetched only once.

    Returns {source_text: translated_text}. English (or any failure) falls back
    to the source string.
    """
    texts = json.loads(texts) if isinstance(texts, str) else (texts or [])
    lang = (lang or "en").strip()
    out = {}
    if lang == "en":
        return {t: t for t in texts}

    to_fetch = []
    for t in texts:
        src = (t or "").strip()
        if not src:
            continue
        cached = frappe.db.get_value(
            "Translation",
            {"language": lang, "source_text": src},
            "translated_text",
        )
        if cached:
            out[src] = cached
        else:
            to_fetch.append(src)

    for src in to_fetch:
        translated = src
        try:
            q = urllib.parse.quote(src)
            url = ("https://translate.googleapis.com/translate_a/single"
                   "?client=gtx&sl=en&tl={}&dt=t&q={}".format(lang, q))
            resp = requests.get(
                url, timeout=10,
                headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
            )
            data = resp.json()
            translated = "".join(seg[0] for seg in data[0] if seg and seg[0])
            if not translated:
                translated = src
        except Exception:
            translated = src
        out[src] = translated
        # Persist to the Translation cache (best effort).
        if translated and translated != src:
            try:
                frappe.get_doc({
                    "doctype": "Translation",
                    "language": lang,
                    "source_text": src,
                    "translated_text": translated,
                }).insert(ignore_permissions=True)
            except Exception:
                pass
    if to_fetch:
        frappe.db.commit()
    return out
