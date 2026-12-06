"""Project definitions and bounded reference selection; no model or account data access."""

from __future__ import annotations

import re

REPO = "https://github.com/HuihanCui/ac215_Megatron/blob/milestone4"
SCOPES = {
    "project": ("own-statistical-definitions", "own-warnings-glossary"),
    "channels": ("own-channels-and-hrv",),
    "devices": ("own-channels-and-hrv", "apple-hkqti-hrv-sdnn", "google-health-hr-hrv"),
    "reconciliation": ("own-reconciliation",),
    "sleep": ("aasm-srs-sleep-2015", "nhlbi-how-much-sleep", "medlineplus-healthy-sleep"),
    "activity": ("hhs-pag-2018", "who-pa-2020"),
    "heart": ("openstax-ap2e-19-4", "openstax-ap2e-19-2"),
}
STOP = set(
    "what which why how does do is are the a an of for to in on my me it and or with "
    "please explain mean means meaning definition reference public according "
    "recommend recommendations guidelines guideline healthops".split()
)


def normalized(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))


def exact_definitions(query: str) -> list[dict]:
    """Resolve only identifiers or known aliases actually present in the tool query."""
    from healthops.tools.daily_summary import DEFINITIONS as daily
    from healthops.tools.period_comparison import PERIOD_DEFINITIONS as period
    from healthops.tools.reconcile import DEFINITIONS as reconciliation

    phrase = " " + normalized(query) + " "
    identifiers = set(re.findall(r"\b[a-z][a-z0-9]*_[a-z0-9_]+\b", query.lower()))
    entries = {}
    for values, filename in [
        (daily, "daily_summary.py"),
        (period, "period_comparison.py"),
        (reconciliation, "reconcile.py"),
    ]:
        for key, text in values.items():
            name = key.removeprefix("warning:")
            # Generic words such as 'interval' or 'estimate' are not exact identifiers.
            if "_" in name:
                entries.setdefault(name, (text, filename))
    aliases = {
        "sample_mean": ("sample mean", "mean of recorded samples"),
        "overlapping_intervals": ("overlapping intervals", "overlapping time intervals"),
        "model_interval": ("q05 q95", "q05 to q95", "nominal 90 interval"),
        "model_estimate": ("q50",),
    }
    entries["model_interval"] = (reconciliation["interval"], "reconcile.py")
    entries["model_estimate"] = (reconciliation["estimate"], "reconcile.py")
    found = []
    for key, (text, filename) in entries.items():
        terms = aliases.get(key, (normalized(key),))
        if (
            (key in identifiers)
            if identifiers
            else any(" " + term + " " in phrase for term in terms)
        ):
            found.append(
                {
                    "source_id": "project-definition-" + key,
                    "source_title": key.replace("_", " ").capitalize(),
                    "publisher": "HealthOps project",
                    "url": f"{REPO}/src/api-service/healthops/tools/{filename}",
                    "license": "Project licence",
                    "section": key,
                    "page": None,
                    "quote_limit_chars": 600,
                    "text": text,
                    "similarity": 1.0,
                }
            )
    # A longer identifier such as daily_summary_not_used must not also return daily_summary.
    return [
        item
        for item in found
        if not any(
            item["section"] != other["section"]
            and normalized(item["section"]) in normalized(other["section"])
            for other in found
        )
    ]


def resolve_scope(query: str, requested: str = "auto") -> str:
    text = normalized(query)
    # Project-specific terms cannot accidentally spill into textbook retrieval.
    if re.search(
        r"\b(reconcil\w*|q50|q05|q95|calibration|model|estimate|prediction interval|attribution)\b",
        text,
    ):
        return "reconciliation"
    if re.search(r"\b(warning|overlap\w*|sample mean|daily total|statistic\w*)\b", text):
        return "project"
    if re.search(r"\b(channel\w*|line\w*|chart\w*|provider\w*)\b", text) and not re.search(
        r"\b(hrv|sdnn|rmssd)\b", text
    ):
        return "channels"
    if requested != "auto":
        return requested
    if re.search(r"\b(sdnn|rmssd|hrv|fitbit|apple|google|channel\w*|device\w*)\b", text):
        return "devices"
    if re.search(r"\b(sleep|sleeping)\b", text):
        return "sleep"
    if re.search(r"\b(activity|exercise|moderate|vigorous)\b", text):
        return "activity"
    if re.search(r"\b(heart|cardiac|pulse)\b", text):
        return "heart"
    return "project"


def terms(text: str) -> set[str]:
    return {word for word in normalized(text).split() if len(word) > 2 and word not in STOP}


def focused_excerpt(text: str, query: str, limit: int = 420) -> str:
    """Select a short contiguous source span. Never paraphrase or glue distant sentences."""
    if len(text) <= limit:
        return text.strip()
    pieces = list(re.finditer(r"[^\n]+(?:\n|$)", text))
    sentences = list(re.finditer(r"[^.!?\n]+(?:[.!?](?=\s|$)|$)", text))
    candidates = sentences or pieces
    wanted = terms(query)
    ranked = sorted(candidates, key=lambda m: len(wanted & terms(m.group())), reverse=True)
    for match in ranked:
        if not wanted.intersection(terms(match.group())):
            continue
        start, end = match.span()
        excerpt = text[start:end].strip()
        if len(excerpt) <= limit:
            return excerpt
    # A long sentence is quoted as a visibly truncated prefix within the original cap.
    start = ranked[0].start() if ranked else 0
    return text[start : start + max(0, limit - 3)].strip() + ("..." if limit >= 3 else "")
