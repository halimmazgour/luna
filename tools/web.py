"""Free web search through DuckDuckGo: no key, no account, no billing."""

from datetime import datetime

from ddgs import DDGS
from ddgs.exceptions import DDGSException

from registry import tool


def _search(query: str, news: bool) -> list[dict]:
    try:
        with DDGS() as ddgs:
            return ddgs.news(query, max_results=6) if news else ddgs.text(query, max_results=6)
    except DDGSException:  # the library raises when nothing is found
        return []


@tool
def web_search(query: str, news: bool = False) -> str:
    """Search the web for current information: news, facts, prices, weather, sports, anything recent.

    Args:
        query: What to search for, e.g. "AI news today". Use real years, not "last year": e.g. "Champions League final 2026 winner".
        news: True to search recent news articles instead of general web pages.
    """
    results = _search(query, news)
    if news and not results:  # nothing in the news: try the normal web
        results = _search(query, news=False)
    lines = []
    for r in results:
        url = r.get("url") or r.get("href") or ""
        if not url.startswith("http"):  # skip ads / redirect links
            continue
        date = f" ({r['date'][:10]})" if r.get("date") else ""
        source = f" - {r['source']}" if r.get("source") else ""
        lines.append(f"{len(lines) + 1}. {r.get('title', '')}{date}{source}\n   {r.get('body', '')}\n   {url}")
    if not lines:
        return f"No results found for '{query}'. Try different, simpler search words."
    today = datetime.now().strftime("%A %d %B %Y")
    return (f"Search results (today is {today}; read the dates to find the most recent answer, "
            f"and answer from these results):\n" + "\n".join(lines))
