"""One test, for every field, of whether a cached record is a research paper.

Credit is 1/N per author, so a one-author news item would earn four times what
an author of a four-author paper does. OpenAlex types much front matter as an
article: news, previews, letters, and notices that reuse the title and authors
of the paper they correct. Decisions about single works belong in
data/excluded-works.csv. Review articles count as research.
"""
import re

NONRESEARCH_TYPES = frozenset({
    "editorial", "erratum", "letter", "book-review", "note", "peer-review", "retraction", "other",
})

# Nature and Science number research separately from news, letters and book
# reviews. A Cell record without the journal's own DOI is a copy.
SCIENCE_DOI = re.compile(r"10\.1126/science\.(?:[a-z]{3}[a-z0-9]+|\d{7})$")
RESEARCH_DOIS = {
    "nature": re.compile(r"10\.1038/(?:nature\d+|s41586-)"),
    "cell": re.compile(r"10\.1016/j\.cell\."),
    "science": SCIENCE_DOI,
    "science-astro": SCIENCE_DOI,
}
NATURE_NEWS = re.compile(r"10\.1038/d\d+")

# Journals whose short items share the research DOI series. Harvests keep the
# page numbers and reference counts of these works.
MEASURED_DOIS = ("10.1126/science.", "10.1016/j.cell.")

# J-GLOBAL adds translated abstract records, without DOIs, for papers already counted.
TRANSLATED = re.compile("[\u3040-\u30ff\u4e00-\u9fff]")

NOTICE = r"(?:corrections?|corrigend(?:um|a)|errat(?:um|a)|retraction|addend(?:um|a))"
WHOSE = r"(?:(?:authors?['’]?s?|publisher['’]?s?|editorial|further)\s+)?"
QUOTE = "[\"“”‘'«`]"
NOTICE_TITLE = re.compile(rf"""
    ^{WHOSE}{NOTICE}(?:\s+notice|\s+note)?
        (?:\s*[:\-–—.]|\s+(?:to|for|on)\s*(?::|{QUOTE}|the\s+(?:paper|article))|\s*$)
  | ^(?:corrigend(?:um|a)|errat(?:um|a)|retraction\ note)\b
  | ^{WHOSE}(?:response|reply|replies|comments?|rebuttal|rejoinder)\s+(?:to|on)\s+(?:the\s+)?
        (?:(?:technical\s+)?comments?\b|{QUOTE}|the\s+(?:paper|article|letter)\b)
  | ^(?:author\ )?(?:reply|comment)\s*:
  | ^reply\ to\ [^:]{{2,60}}:
  | (?::|\.|\s[-–—])\s*(?:comment|{WHOSE}(?:reply|response)|{NOTICE})\s*\.?\s*$
  | \breply\)?\s*:?\s*$
""", re.IGNORECASE | re.VERBOSE)

JOURNAL_BUSINESS = re.compile(r"""
    ^(?:foreword|preface|(?:guest\ )?editorial|editor(?:-in-chief)?['’]s\ (?:message|note|introduction))\b
  | \bguest\ editorial\W*(?:part\ \w+)?$ | \ban\ editorial\ by\b
  | ^(?:introduction|overview)\ (?:to|for)\ (?:the\ )?(?:\d{4}\ )?(?:special\ (?:(?:bio-)?section|issue|collection|feature)|the\ issue\ on)\b
  | ^special\ (?:issue|section)\ on\b
  | ^(?:introduction\ of\ |introducing\ |a\ warm\ welcome\ to\ |welcome\ to\ )?(?:a\ |our\ |the\ )?new\ (?:t-?ed\ )?(?:associate\ )?editors?\b
  | ^(?:change|transition|changes|transitions)\ (?:of|in)\ (?:an?\ |the\ )?editor
  | ^(?:a\ )?message\ from\ the\b | \bmessage\ from\ the\ (?:incoming|outgoing|new)\ editor
  | \b(?:new|founding|outgoing)\ editor-in-chief\W*(?:editorial)?$ | ^associate\ editor\ retiring
  | ^kudos\ to\ our\b | ^in\ praise\ of\ .*\beditors\b | \boutstanding\ (?:associate\ editors|reviewers)\b
  | ^(?:in\ |an\ )appreciation\b.*\breviewers\b | \b(?:reviewers?\ list|reviewer\ appreciation)\b
  | ^welcome\ (?:message|from\ the)\b | ^\W*welcome\ message | ^announcement:
  | ^what\ is\ in\ a\ page\ charge | ^confidentiality\ of\ the\ review\ process | ^proper\ referencing\ of\ prior\ art
  | ^(?:a\ )?(?:thank\ you|thanks|appreciation|acknowledge?ment|list|recognition)\b.*\breviewers\b
  | ^(?:in\ this\ issue(?:\ -\ technically)?|research\ highlights?|table\ of\ contents|front\ cover|information\ for\ authors)$
""", re.IGNORECASE | re.VERBOSE)


def doi_of(work):
    return re.sub(r"^https?://(?:dx\.)?doi\.org/", "", (work.get("doi") or "").strip().lower())


def is_notice(title):
    """Corrections, comments and replies, which repeat or discuss another paper."""
    return bool(NOTICE_TITLE.search(re.sub(r"<[^>]+>", "", title or "").strip()))


def is_journal_business(title):
    """Forewords, editor changes and thanks to reviewers."""
    return bool(JOURNAL_BUSINESS.search(re.sub(r"<[^>]+>", "", title or "").strip()))


def length_fields(work):
    """The page data is_short_item needs, for the journals that need it."""
    if not doi_of(work).startswith(MEASURED_DOIS):
        return {}
    return {key: work.get(key) for key in ("biblio", "referenced_works_count")}


def is_short_item(work):
    """Letters, previews and corrections that share the research DOI series."""
    doi, references = doi_of(work), work.get("referenced_works_count")
    if not doi.startswith(MEASURED_DOIS) or references is None:
        return False
    if references == 0:
        return True
    pages = work.get("biblio") or {}
    first, last = (str(pages.get(key) or "").strip() for key in ("first_page", "last_page"))
    if doi.startswith("10.1126/science."):
        return first.isdigit() and last.isdigit() and int(last) - int(first) <= 2 and references < 10
    return bool(first) and first == last and references < 5


def is_research(work, venue=None):
    if (work.get("type") or "").lower() in NONRESEARCH_TYPES:
        return False
    doi = doi_of(work)
    series = RESEARCH_DOIS.get(venue)
    if (series and not series.match(doi)) or NATURE_NEWS.match(doi):
        return False
    if not doi and TRANSLATED.search(work.get("title") or ""):
        return False
    title = work.get("title")
    return not (is_notice(title) or is_journal_business(title) or is_short_item(work))
