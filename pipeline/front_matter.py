"""Front matter that OpenAlex types as an article: news, previews and one-page introductions."""
import re


def is_research_article(w, vkey):
    wtype = w.get("type")
    # Disqualify errata, editorials, book reviews, letters
    if wtype in ("editorial", "erratum", "letter", "book-review", "note"):
        return False

    doi = (w.get("doi") or "").lower()

    # Nature portfolio front-matter / magazine items (d41586, d41587, etc.)
    if re.search(r"10\.1038/d\d+", doi):
        return False

    # Science: Exclude news, policy, perspectives without research content
    if vkey == "science" or "10.1126/science" in doi:
        refs = w.get("referenced_works_count")
        if refs is not None and refs == 0:
            return False
        b = w.get("biblio") or {}
        fp = str(b.get("first_page") or "").strip()
        lp = str(b.get("last_page") or "").strip()
        if fp.startswith("e") or lp.startswith("e"):
            return True
        if fp and lp and fp.isdigit() and lp.isdigit():
            if (int(lp) - int(fp) <= 2) and (refs is None or refs < 10):
                return False

    # Cell: Exclude Previews / Voices / Introductions
    if vkey == "cell" or "10.1016/j.cell" in doi:
        refs = w.get("referenced_works_count")
        if refs is not None and refs == 0:
            return False
        b = w.get("biblio") or {}
        fp = str(b.get("first_page") or "").strip()
        lp = str(b.get("last_page") or "").strip()
        if fp and lp and fp == lp and not fp.endswith(".e1") and (refs is None or refs < 5):
            return False

    return True
