"""Fetch public background independently of personal evidence and database access."""

import re
from html import unescape
from time import monotonic
from urllib.parse import quote

import httpx

from healthops.assistant.reference_safety import suspicious_text

HEADERS = {"User-Agent": "HealthOps/1.0 (https://github.com/HuihanCui/ac215_Megatron)"}
SLEEP = "https://www.cdc.gov/sleep/about/index.html"
SLEEP_TIPS = (
    "Going to bed and getting up at the same time every day.",
    "Keeping your bedroom quiet, relaxing, and at a cool temperature.",
)
CACHE = {}


def safe_topic(topic):
    return bool(
        re.fullmatch(r"[A-Za-z][A-Za-z -]{0,64}", topic)
        and len(topic.split()) <= 6
        and not re.search(
            r"\b(my|mine|your|patient|name|address|email|yesterday|today)\b", topic, re.I
        )
    )


async def search_wikipedia(topic):
    """Search Wikipedia for a public health concept selected during routing."""
    return await lookup(topic, "definition")


async def lookup(topic, kind):
    key = (kind, topic.casefold())
    cached = CACHE.get(key)
    if cached and monotonic() - cached[0] < 3600:
        return cached[1].copy()
    result = {"status": "no_match", "kind": kind}
    if not safe_topic(topic):
        return result
    try:
        async with httpx.AsyncClient(timeout=4, headers=HEADERS) as client:
            if kind == "guidance":
                if re.search(r"sleep|bedtime|bedroom|circadian", topic, re.I):
                    url, title, tips = SLEEP, "CDC · About Sleep", SLEEP_TIPS
                elif re.search(r"physical activity|exercise|walking", topic, re.I):
                    url = "https://www.cdc.gov/physical-activity-basics/adding-adults/index.html"
                    title = "CDC · Adult activity"
                    tips = (
                        "Some physical activity is better than none.",
                        "For example, you can be physically active for "
                        "30 minutes a day, 5 days a week.",
                    )
                else:
                    return result
                response = await client.get(url)
                response.raise_for_status()
                plain = " ".join(unescape(re.sub("<[^>]+>", " ", response.text)).split())
                extract = " ".join(tip for tip in tips if tip in plain)
            else:
                response = await client.get(
                    "https://en.wikipedia.org/w/api.php",
                    params={
                        "action": "query",
                        "format": "json",
                        "generator": "search",
                        "gsrsearch": topic,
                        "gsrlimit": 1,
                        "prop": "extracts|pageprops",
                        "exintro": 1,
                        "explaintext": 1,
                        "exsentences": 1,
                    },
                )
                response.raise_for_status()
                pages = response.json().get("query", {}).get("pages", {})
                if not pages:
                    return result
                page = next(iter(pages.values()))
                if "disambiguation" in page.get("pageprops", {}):
                    return result
                title = page["title"]
                extract = page.get("extract", "").strip()
                # Search can return a suggestion for an unrelated or misspelled term.
                words = set(re.findall("[a-z]+", topic.lower())) - {"a", "of", "the", "and"}
                if not words.intersection(re.findall("[a-z]+", (title + " " + extract).lower())):
                    return result
                url = "https://en.wikipedia.org/wiki/" + quote(title.replace(" ", "_"), safe="")
            if extract and not suspicious_text(extract + " " + title):
                result.update(status="used", title=title, url=url, excerpt=extract[:600])
                if len(CACHE) >= 128:
                    CACHE.pop(next(iter(CACHE)))
                CACHE[key] = (monotonic(), result.copy())
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        result["status"] = "unavailable"
    return result
