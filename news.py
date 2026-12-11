"""Publisher RSS and transparent headline tone classification."""
from concurrent.futures import ThreadPoolExecutor
from html import unescape
import re
from urllib.parse import urlsplit

import requests

FEEDS = {
    "Dawn": "https://www.dawn.com/feeds/business",
    "CNBC Markets": "https://www.cnbc.com/id/100003114/device/rss/rss.html",
    "Yahoo Finance": "https://finance.yahoo.com/news/rssindex",
    "CoinDesk": "https://www.coindesk.com/arc/outboundfeeds/rss/",
}
POSITIVE = {"gain", "gains", "rally", "surge", "growth", "rebound", "rises", "rise", "higher", "jump", "beats"}
NEGATIVE = {"fall", "falls", "loss", "losses", "plunge", "slump", "decline", "drops", "lower", "crisis", "misses"}
ALIASES = {"btc": "bitcoin", "eth": "ethereum", "pkr": "rupee", "gc": "gold", "aapl": "apple"}
STOP = {"news", "market", "latest", "today", "investing", "financial", "for", "and", "usd", "price"}


def plain(text):
    return " ".join(unescape(re.sub(r"<[^>]*>", " ", text)).split())


def sentiment(text):
    words = set(re.findall(r"[a-z]+", text.lower()))
    positive, negative = words & POSITIVE, words & NEGATIVE
    if positive and negative:
        return "Mixed or uncertain", "The headline contains conflicting signals. Check the underlying data."
    if positive:
        return "Positive", "The headline describes favorable developments. Check whether they affect this asset."
    if negative:
        return "Negative", "The headline flags adverse developments. Check exposure and verify the magnitude."
    return "Neutral", "There is no clear directional cue in the headline."


def feed(item):
    import feedparser
    publisher, url = item
    try:
        response = requests.get(url, timeout=8, headers={"User-Agent": "Mozilla/5.0 WealthPathAI RSS reader"})
        response.raise_for_status()
        entries = feedparser.parse(response.content).entries
    except requests.RequestException:
        return []
    articles = []
    for entry in entries[:35]:
        link = entry.get("link", "")
        if urlsplit(link).scheme not in {"https", "http"} or not urlsplit(link).hostname:
            continue
        title = plain(entry.get("title", ""))
        if not title:
            continue
        tone, implications = sentiment(title)
        articles.append({
            "title": title, "publisher": plain(entry.get("source", {}).get("title") or publisher),
            "url": link, "published": entry.get("published") or entry.get("updated"),
            "summary": plain(entry.get("summary", ""))[:420], "sentiment": tone,
            "implications": implications, "sort_date": tuple(entry.get("published_parsed") or ()),
        })
    return articles


def headlines():
    with ThreadPoolExecutor(max_workers=len(FEEDS)) as pool:
        entries = [article for batch in pool.map(feed, FEEDS.items()) for article in batch]
    return sorted(entries, key=lambda row: row["sort_date"], reverse=True)


def search(articles, query, limit=5):
    keywords = {ALIASES.get(word, word) for word in re.findall(r"[a-z0-9]+", query.lower())
                if len(word) > 1 and word not in STOP}
    candidates = []
    seen = set()
    for row in articles:
        words = set(re.findall(r"[a-z0-9]+", f"{row['title']} {row['summary']}".lower()))
        score = len(keywords & words)
        if (score or not keywords) and row["url"] not in seen:
            seen.add(row["url"])
            candidates.append((score, row))
    candidates.sort(key=lambda item: item[0], reverse=True)
    return [{key: val for key, val in row.items() if key != "sort_date"}
            for _, row in candidates[:limit]]

