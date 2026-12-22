"""Portable source adapters and normalized evidence model for AI Daily."""

from __future__ import annotations

import html
import json
import os
import re
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Protocol
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

import requests
from bs4 import BeautifulSoup


# These publishers include article text in at least some feed entries. Only use
# the text delivered by the feed itself, never fetch arbitrary links in it.
APPLICATION_FEEDS = {
    "亚马逊云科技中文博客": (
        "https://aws.amazon.com/cn/blogs/china/feed/",
        ("点单", "门店", "图纸", "表格", "客户案例", "客服", "质检", "审批", "投标",
         "办公", "人工审核", "单据", "营销", "报表", "销售", "文档处理", "制造业"),
    ),
    "Microsoft Dynamics 365": (
        "https://www.microsoft.com/en-us/dynamics-365/blog/feed/",
        ("expense agent", "copilot", "AI agent", "invoice processing", "sales order agent",
         "customer service agent", "intelligent order", "automate"),
    ),
    "HubSpot 客服": (
        "https://blog.hubspot.com/service/rss.xml",
        ("AI customer service", "AI support", "virtual agent", "AI agent", "customer service automation",
         "AI chatbot", "automated support", "AI-powered"),
    ),
    "Salesforce": (
        "https://www.salesforce.com/blog/feed/",
        ("customer service", "sales assistant", "agentforce", "customer story", "AI agent",
         "customer zero", "sales teams", "support team", "AI adoption"),
    ),
    "HubSpot 营销": (
        "https://blog.hubspot.com/marketing/rss.xml",
        ("AI search", "AI-generated answers", "AI and search", "AI marketing",
         "answer engine optimization", "AI referrals", "AI visibility"),
    ),
    "Zoom": (
        "https://www.zoom.com/en/blog/feed/",
        ("AI customer service", "AI quality assurance", "AI support", "AI companion",
         "virtual agent", "automated quality", "contact center"),
    ),
    "AWS Machine Learning": (
        "https://aws.amazon.com/blogs/machine-learning/feed/",
        ("customer service", "contact center", "operations teams", "customer support",
         "document", "invoices", "audit", "manual review", "warehouse", "manufacturing",
         "claims processing", "dashboard", "sales team", "call center", "retail"),
    ),
}


class SourceStatus(str, Enum):
    ACTIVE = "active"
    DEGRADED = "degraded"
    SKIPPED = "skipped"
    FAILED = "failed"


class SourceTier(str, Enum):
    OFFICIAL = "official"
    COMMUNITY = "community"
    AGGREGATOR = "aggregator"


class SignalType(str, Enum):
    """The kind of judgment the editor may make about a source item."""

    STORY = "story"
    SOCIAL = "social"
    TREND = "trend"
    OPPORTUNITY = "opportunity"


@dataclass(frozen=True)
class SourceContext:
    target_date: date
    limit: int = 12
    env: Mapping[str, str] = field(default_factory=lambda: os.environ)
    historical: bool = False


@dataclass
class SourceItem:
    source: str
    title: str
    url: str
    summary: str = ""
    published_at: str | None = None
    fetched_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    author: str | None = None
    engagement: dict[str, int | float | None] = field(default_factory=dict)
    source_tier: SourceTier = SourceTier.AGGREGATOR
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class SourceResult:
    source: str
    status: SourceStatus
    items: list[SourceItem] = field(default_factory=list)
    error: str | None = None
    signal_type: SignalType = SignalType.STORY

    @classmethod
    def from_dicts(
        cls,
        source: str,
        tier: SourceTier,
        items: Iterable[Mapping[str, Any]],
        *,
        status: SourceStatus = SourceStatus.ACTIVE,
        metadata: Mapping[str, Any] | None = None,
        signal_type: SignalType = SignalType.STORY,
    ) -> "SourceResult":
        normalized = []
        for raw in items:
            title = str(
                raw.get("title")
                or raw.get("name")
                or raw.get("text")
                or ""
            ).strip()
            url = str(raw.get("url") or raw.get("link") or "").strip()
            if not title or not _valid_http_url(url):
                continue
            item_metadata = dict(raw.get("metadata") or {})
            if metadata:
                item_metadata.update(metadata)
            item_metadata.setdefault("signal_type", signal_type.value)
            engagement = dict(raw.get("engagement") or {})
            for key in (
                "score",
                "comments",
                "replies",
                "likes",
                "retweets",
                "reposts",
                "stars",
                "upvotes",
                "views",
                "favorites",
            ):
                if key in raw and raw.get(key) is not None:
                    engagement[key] = raw.get(key)
            normalized.append(
                SourceItem(
                    source=source,
                    title=title,
                    url=url,
                    summary=str(
                        raw.get("summary")
                        or raw.get("description")
                        or raw.get("desc")
                        or raw.get("selftext")
                        or ""
                    ).strip(),
                    published_at=_normalize_date(
                        raw.get("published_at")
                        or raw.get("date")
                        or raw.get("pubDate")
                    ),
                    author=(
                        str(raw.get("author")).strip()
                        if raw.get("author") is not None
                        else None
                    ),
                    engagement=engagement,
                    source_tier=tier,
                    metadata=item_metadata,
                )
            )
        resolved_status = status if normalized else SourceStatus.SKIPPED
        return cls(source, resolved_status, normalized, signal_type=signal_type)


class SourceAdapter(Protocol):
    name: str

    def fetch(self, context: SourceContext) -> SourceResult: ...


class HttpTransport(Protocol):
    def get_text(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        timeout: int = 20,
    ) -> str: ...

    def get_json(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        timeout: int = 20,
    ) -> Any: ...

    def post_json(
        self,
        url: str,
        payload: Mapping[str, Any],
        *,
        headers: Mapping[str, str] | None = None,
        timeout: int = 20,
    ) -> Any: ...


class RequestsTransport:
    def get_text(self, url, *, headers=None, timeout=20):
        response = requests.get(url, headers=headers, timeout=timeout)
        response.raise_for_status()
        return response.text

    def get_json(self, url, *, headers=None, timeout=20):
        response = requests.get(url, headers=headers, timeout=timeout)
        response.raise_for_status()
        return response.json()

    def post_json(self, url, payload, *, headers=None, timeout=20):
        response = requests.post(
            url,
            json=payload,
            headers=headers,
            timeout=timeout,
        )
        response.raise_for_status()
        return response.json()


class CallableSource:
    """Wrap an existing fetch function in the normalized source contract."""

    def __init__(
        self,
        name: str,
        tier: SourceTier,
        fetcher: Callable[[SourceContext], list[Mapping[str, Any]]],
        *,
        supports_historical: bool = True,
        signal_type: SignalType = SignalType.STORY,
    ):
        self.name = name
        self.tier = tier
        self.fetcher = fetcher
        self.supports_historical = supports_historical
        self.signal_type = signal_type

    def fetch(self, context: SourceContext) -> SourceResult:
        if context.historical and not self.supports_historical:
            return SourceResult(
                self.name,
                SourceStatus.SKIPPED,
                error="historical retrieval is unavailable for this source",
            )
        try:
            return SourceResult.from_dicts(
                self.name,
                self.tier,
                self.fetcher(context)[: context.limit],
                signal_type=self.signal_type,
            )
        except Exception as error:
            return SourceResult(
                self.name,
                SourceStatus.FAILED,
                error=f"{type(error).__name__}: {error}",
            )


class ApplicationNotesSource:
    """Read the editor's dated notes on opened primary sources, never search snippets."""

    name = "应用原文"
    signal_type = SignalType.STORY
    supports_historical = False

    def fetch(self, context: SourceContext) -> SourceResult:
        path = context.env.get("AI_APPLICATION_FILE")
        if not path or context.historical:
            return SourceResult(self.name, SourceStatus.SKIPPED)
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            if (not isinstance(data, dict) or data.get("date") != context.target_date.isoformat()
                    or not isinstance(data.get("items"), list)):
                raise ValueError("invalid application notes date or items")
        except (OSError, ValueError):
            return SourceResult(self.name, SourceStatus.FAILED, error="unreadable or mismatched application notes")
        notes = []
        for entry in data["items"][:min(context.limit, 8)]:
            keys = ("publisher", "title", "url", "published_at", "summary", "kind")
            if not isinstance(entry, dict) or any(not isinstance(entry.get(k), str) for k in keys):
                continue
            publisher, title, url, published, summary, kind = (" ".join(entry[k].split()) for k in keys)
            try:
                link = urlsplit(url)
                day = date.fromisoformat(published)
            except ValueError:
                continue
            if (not publisher or not title or not 50 <= len(summary) <= 1100 or day > context.target_date
                    or (context.target_date - day).days > 6
                    or kind not in ("使用方复盘", "厂商访谈", "公开数据", "操作说明")
                    or link.scheme != "https" or not link.hostname or link.username is not None
                    or link.hostname.removeprefix("www.") in ("github.com", "aihot.news")
                    or re.search(r"[\s<>\[\]()]", url)):
                continue
            notes.append({
                "title": title[:200], "url": url, "published_at": published, "author": publisher[:80],
                "summary": f"{publisher[:80]}（{kind}，{published}）记录了以下内容。{summary}",
                "metadata": {"material_kind": "application_notes"},
            })
        result = SourceResult.from_dicts(self.name, SourceTier.AGGREGATOR, notes)
        if len(notes) < len(data["items"]):
            result.error = "some application notes were incomplete or outside the window"
        return result


class OpenAINewsSource:
    name = "OpenAI"
    url = "https://openai.com/news/rss.xml"
    signal_type = SignalType.STORY

    def __init__(self, transport: HttpTransport | None = None):
        self.transport = transport or RequestsTransport()

    def fetch(self, context: SourceContext) -> SourceResult:
        try:
            items = _parse_rss(self.transport.get_text(self.url))[: context.limit]
            return SourceResult.from_dicts(self.name, SourceTier.OFFICIAL, items)
        except Exception as error:
            return _failed(self.name, error)


class OfficialRssSource:
    """Read an official RSS/Atom feed with optional topic filtering."""

    def __init__(
        self,
        name: str,
        url: str,
        *,
        keywords: Iterable[str] = (),
        read_article: bool = False,
        transport: HttpTransport | None = None,
        signal_type: SignalType = SignalType.STORY,
        tier: SourceTier = SourceTier.OFFICIAL,
    ):
        self.name = name
        self.url = url
        self.keywords = tuple(keyword.casefold() for keyword in keywords)
        self.read_article = read_article and tier == SourceTier.OFFICIAL
        self.transport = transport or RequestsTransport()
        self.signal_type = signal_type
        self.tier = tier

    def fetch(self, context: SourceContext) -> SourceResult:
        try:
            items = _parse_rss(self.transport.get_text(self.url), include_body=self.read_article)
            if self.keywords:
                items = [
                    item
                    for item in items
                    if any(
                        keyword in f"{item.get('title', '')} {item.get('summary', '')}".casefold()
                        for keyword in self.keywords
                    )
                ]
            items = items[:context.limit]
            for item in items:
                body = item.pop("article_html", "")
                if body and (excerpt := _application_excerpt(body)):
                    item["summary"] = excerpt
                    item["metadata"]["material_kind"] = "publisher_excerpt"
            return SourceResult.from_dicts(
                self.name,
                self.tier,
                items,
                signal_type=self.signal_type,
            )
        except Exception as error:
            return _failed(self.name, error)


class FollowBuildersSource:
    """Read the central Follow Builders feeds for builder and podcast signals."""

    name = "Follow Builders"
    supports_historical = False
    signal_type = SignalType.SOCIAL
    feed_urls = {
        "x": "https://raw.githubusercontent.com/zarazhangrui/follow-builders/main/feed-x.json",
        "podcasts": "https://raw.githubusercontent.com/zarazhangrui/follow-builders/main/feed-podcasts.json",
        "blogs": "https://raw.githubusercontent.com/zarazhangrui/follow-builders/main/feed-blogs.json",
    }

    def __init__(self, transport: HttpTransport | None = None):
        self.transport = transport or RequestsTransport()

    def fetch(self, context: SourceContext) -> SourceResult:
        if context.historical:
            return SourceResult(
                self.name,
                SourceStatus.SKIPPED,
                error="historical retrieval is unavailable for the central feed",
            )

        try:
            feeds = {
                key: json.loads(self.transport.get_text(url))
                for key, url in self.feed_urls.items()
            }
            items = _follow_builders_items(feeds)
            return SourceResult.from_dicts(
                self.name,
                SourceTier.AGGREGATOR,
                items[: context.limit],
                metadata={"retrieval": "follow-builders-central-feed"},
                signal_type=self.signal_type,
            )
        except Exception as error:
            return _failed(self.name, error)


class AnthropicNewsSource:
    name = "Anthropic"
    sitemap_url = "https://www.anthropic.com/sitemap.xml"
    newsroom_url = "https://www.anthropic.com/news"
    signal_type = SignalType.STORY

    def __init__(self, transport: HttpTransport | None = None):
        self.transport = transport or RequestsTransport()

    def fetch(self, context: SourceContext) -> SourceResult:
        try:
            sitemap = self.transport.get_text(self.sitemap_url)
            dates = _parse_sitemap_dates(sitemap)
            soup = BeautifulSoup(
                self.transport.get_text(self.newsroom_url),
                "html.parser",
            )
            items = []
            seen = set()
            for anchor in soup.find_all("a", href=True):
                url = urljoin(self.newsroom_url, anchor["href"])
                if "/news/" not in url or url in seen:
                    continue
                heading = anchor.find(["h1", "h2", "h3", "h4"])
                title_node = heading or anchor
                title = " ".join(
                    title_node.get_text(" ", strip=True).split()
                )
                if not title:
                    continue
                summary_node = anchor.find("p")
                seen.add(url)
                items.append({
                    "title": title,
                    "url": url,
                    "summary": (
                        " ".join(summary_node.get_text(" ", strip=True).split())
                        if summary_node
                        else ""
                    ),
                    "published_at": dates.get(url),
                })
            return SourceResult.from_dicts(
                self.name,
                SourceTier.OFFICIAL,
                items[: context.limit],
            )
        except Exception as error:
            return _failed(self.name, error)


class LinuxDoSource:
    name = "Linux.do"
    supports_historical = False
    url = "https://linux.do/latest.rss"
    signal_type = SignalType.SOCIAL

    def __init__(
        self,
        transport: HttpTransport | None = None,
        fallback: Callable[[], list[Mapping[str, Any]]] | None = None,
    ):
        self.transport = transport or RequestsTransport()
        self.fallback = fallback

    def fetch(self, context: SourceContext) -> SourceResult:
        try:
            items = _parse_rss(self.transport.get_text(self.url))[: context.limit]
            result = SourceResult.from_dicts(
                self.name,
                SourceTier.COMMUNITY,
                items,
                signal_type=self.signal_type,
            )
            if result.items:
                return result
        except Exception as error:
            primary_error = error
        else:
            primary_error = RuntimeError("RSS returned no usable topics")
        return _run_fallback(
            self.name,
            SourceTier.COMMUNITY,
            self.fallback,
            primary_error,
            context.limit,
        )


class RedditSource:
    name = "Reddit"
    supports_historical = False
    signal_type = SignalType.SOCIAL

    def __init__(
        self,
        transport: HttpTransport | None = None,
        *,
        subreddits: tuple[str, ...] = (
            "MachineLearning",
            "LocalLLaMA",
            "ClaudeCode",
            "OpenAI",
            "ArtificialIntelligence",
            "ExperiencedDevs",
        ),
        fallback: Callable[[], list[Mapping[str, Any]]] | None = None,
    ):
        self.transport = transport or RequestsTransport()
        self.subreddits = subreddits
        self.fallback = fallback

    def fetch(self, context: SourceContext) -> SourceResult:
        items = []
        errors = []
        per_subreddit = max(5, min(context.limit, 25))
        headers = {"User-Agent": "ai-daily/1.0"}
        for subreddit in self.subreddits:
            url = (
                f"https://www.reddit.com/r/{subreddit}/hot.json"
                f"?limit={per_subreddit}"
            )
            try:
                payload = self.transport.get_json(url, headers=headers)
                for child in payload.get("data", {}).get("children", []):
                    post = child.get("data") or {}
                    permalink = post.get("permalink") or ""
                    items.append({
                        "title": post.get("title"),
                        "url": urljoin("https://www.reddit.com", permalink),
                        "summary": post.get("selftext") or "",
                        "published_at": _epoch_date(post.get("created_utc")),
                        "author": post.get("author"),
                        "engagement": {
                            "score": post.get("score", 0),
                            "comments": post.get("num_comments", 0),
                        },
                    })
            except Exception as error:
                errors.append(f"{subreddit}: {error}")
        result = SourceResult.from_dicts(
            self.name,
            SourceTier.COMMUNITY,
            items[: context.limit],
            signal_type=self.signal_type,
        )
        if result.items:
            if errors:
                result.status = SourceStatus.DEGRADED
                result.error = "; ".join(errors)
            return result
        return _run_fallback(
            self.name,
            SourceTier.COMMUNITY,
            self.fallback,
            RuntimeError("; ".join(errors) or "public Reddit returned no items"),
            context.limit,
        )


class XSource:
    name = "X/Twitter"
    supports_historical = False
    endpoint = "https://api.x.com/2/tweets/search/recent"
    signal_type = SignalType.SOCIAL

    def __init__(
        self,
        transport: HttpTransport | None = None,
        *,
        query: str = "AI OR LLM",
        fallback: Callable[[], list[Mapping[str, Any]]] | None = None,
    ):
        self.transport = transport or RequestsTransport()
        self.query = query
        self.fallback = fallback

    @classmethod
    def recent_search_url(cls, query: str, limit: int) -> str:
        params = {
            "query": f"({query}) -is:retweet",
            "max_results": max(10, min(100, limit)),
            "tweet.fields": "created_at,public_metrics,author_id",
            "expansions": "author_id",
            "user.fields": "username",
        }
        return f"{cls.endpoint}?{urlencode(params)}"

    def fetch(self, context: SourceContext) -> SourceResult:
        token = context.env.get("X_BEARER_TOKEN")
        if token:
            try:
                payload = self.transport.get_json(
                    self.recent_search_url(self.query, context.limit),
                    headers={"Authorization": f"Bearer {token}"},
                )
                users = {
                    user["id"]: user
                    for user in payload.get("includes", {}).get("users", [])
                }
                items = []
                for post in payload.get("data", []):
                    username = users.get(post.get("author_id"), {}).get(
                        "username",
                        "",
                    )
                    post_id = post.get("id")
                    if not username or not post_id:
                        continue
                    metrics = post.get("public_metrics") or {}
                    items.append({
                        "title": post.get("text"),
                        "summary": post.get("text"),
                        "url": f"https://x.com/{username}/status/{post_id}",
                        "author": username,
                        "published_at": post.get("created_at"),
                        "engagement": {
                            "likes": metrics.get("like_count", 0),
                            "reposts": metrics.get("retweet_count", 0),
                            "replies": metrics.get("reply_count", 0),
                            "quotes": metrics.get("quote_count", 0),
                        },
                    })
                result = SourceResult.from_dicts(
                    self.name,
                    SourceTier.COMMUNITY,
                    items,
                    metadata={"retrieval": "official-api"},
                    signal_type=self.signal_type,
                )
                if result.items:
                    return result
                primary_error = RuntimeError("official X API returned no items")
            except Exception as error:
                primary_error = error
        else:
            primary_error = RuntimeError("X_BEARER_TOKEN is not configured")
        return _run_fallback(
            self.name,
            SourceTier.COMMUNITY,
            self.fallback,
            primary_error,
            context.limit,
        )


class XiaohongshuSource:
    name = "Xiaohongshu"
    supports_historical = False
    signal_type = SignalType.SOCIAL

    def __init__(
        self,
        transport: HttpTransport | None = None,
        *,
        query: str = "AI 人工智能",
        fallback: Callable[[], list[Mapping[str, Any]]] | None = None,
    ):
        self.transport = transport or RequestsTransport()
        self.query = query
        self.fallback = fallback

    def fetch(self, context: SourceContext) -> SourceResult:
        base = (context.env.get("XIAOHONGSHU_API_BASE") or "").rstrip("/")
        if base:
            try:
                login = self.transport.get_json(
                    f"{base}/api/v1/login/status",
                    timeout=8,
                )
                if not login.get("data", {}).get("is_logged_in"):
                    raise RuntimeError("Xiaohongshu MCP is not logged in")
                payload = {
                    "keyword": self.query,
                    "filters": {
                        "sort_by": "综合",
                        "note_type": "不限",
                        "publish_time": "一周内",
                        "search_scope": "不限",
                        "location": "不限",
                    },
                }
                response = self.transport.post_json(
                    f"{base}/api/v1/feeds/search",
                    payload,
                )
                items = []
                for feed in response.get("data", {}).get("feeds", []):
                    note = feed.get("noteCard") or {}
                    feed_id = feed.get("id") or note.get("noteId")
                    if not feed_id:
                        continue
                    token = feed.get("xsecToken") or note.get("xsecToken") or ""
                    url = f"https://www.xiaohongshu.com/explore/{feed_id}"
                    if token:
                        url += f"?xsec_token={token}"
                    interactions = note.get("interactInfo") or {}
                    user = note.get("user") or {}
                    items.append({
                        "title": note.get("displayTitle") or note.get("title"),
                        "summary": note.get("desc") or "",
                        "url": url,
                        "author": user.get("nickname"),
                        "published_at": _milliseconds_date(note.get("time")),
                        "engagement": {
                            "likes": _chinese_count(
                                interactions.get("likedCount")
                            ),
                            "comments": _chinese_count(
                                interactions.get("commentCount")
                            ),
                            "favorites": _chinese_count(
                                interactions.get("collectedCount")
                            ),
                        },
                    })
                result = SourceResult.from_dicts(
                    self.name,
                    SourceTier.COMMUNITY,
                    items[: context.limit],
                    metadata={"retrieval": "xiaohongshu-mcp"},
                    signal_type=self.signal_type,
                )
                if result.items:
                    return result
                primary_error = RuntimeError(
                    "Xiaohongshu MCP returned no usable notes"
                )
            except Exception as error:
                primary_error = error
        else:
            primary_error = RuntimeError(
                "XIAOHONGSHU_API_BASE is not configured"
            )
        return _run_fallback(
            self.name,
            SourceTier.COMMUNITY,
            self.fallback,
            primary_error,
            context.limit,
        )


class SourceRegistry:
    def __init__(self, adapters: Iterable[SourceAdapter]):
        self.adapters = list(adapters)

    def fetch_all(self, context: SourceContext) -> dict[str, SourceResult]:
        fetched: dict[str, SourceResult] = {}
        with ThreadPoolExecutor(
            max_workers=max(1, min(8, len(self.adapters)))
        ) as executor:
            futures = {
                executor.submit(adapter.fetch, context): adapter
                for adapter in self.adapters
                if not (
                    context.historical
                    and not getattr(adapter, "supports_historical", True)
                )
            }
            for adapter in self.adapters:
                if (
                    context.historical
                    and not getattr(adapter, "supports_historical", True)
                ):
                    fetched[adapter.name] = SourceResult(
                        adapter.name,
                        SourceStatus.SKIPPED,
                        error="historical retrieval is unavailable for this source",
                    )
            for future in as_completed(futures):
                adapter = futures[future]
                try:
                    fetched[adapter.name] = future.result()
                except Exception as error:
                    fetched[adapter.name] = _failed(adapter.name, error)

        seen_urls = set()
        ordered = {}
        for adapter in self.adapters:
            result = fetched[adapter.name]
            result.signal_type = getattr(
                adapter,
                "signal_type",
                result.signal_type,
            )
            for item in result.items:
                item.metadata["signal_type"] = result.signal_type.value
            deduplicated = []
            for item in result.items:
                identities = {_canonical_url(item.url)}
                if item.metadata.get("original_url"):
                    identities.add(_canonical_url(item.metadata["original_url"]))
                if identities & seen_urls:
                    continue
                seen_urls.update(identities)
                deduplicated.append(item)
            result.items = deduplicated
            ordered[adapter.name] = result
        return ordered


def _failed(source: str, error: Exception) -> SourceResult:
    return SourceResult(
        source,
        SourceStatus.FAILED,
        error=f"{type(error).__name__}: {error}",
    )


def _run_fallback(
    source: str,
    tier: SourceTier,
    fallback: Callable[[], list[Mapping[str, Any]]] | None,
    primary_error: Exception,
    limit: int,
) -> SourceResult:
    if fallback is None:
        return SourceResult(
            source,
            SourceStatus.SKIPPED,
            error=str(primary_error),
        )
    try:
        result = SourceResult.from_dicts(
            source,
            tier,
            fallback()[:limit],
            status=SourceStatus.DEGRADED,
            metadata={"retrieval": "browser-fallback"},
        )
        result.error = str(primary_error)
        return result
    except Exception as error:
        return SourceResult(
            source,
            SourceStatus.FAILED,
            error=f"{primary_error}; fallback failed: {error}",
        )


def _application_excerpt(body: str) -> str:
    """Keep whole publisher paragraphs about usage, checks and limits within audit capacity."""
    soup = BeautifulSoup(body, "html.parser")
    for element in soup.select("pre,script,style,aside,form,nav,footer,table,figure"):
        element.decompose()
    paragraphs = []
    for node in soup.select("p,li"):
        if node.find_parent("li"):
            continue
        text = " ".join(node.get_text(" ", strip=True).split())
        if re.match(r"^(?:Figure|Table|图|表)\s*\d+[\s.：:]", text, re.I):
            continue
        if 34 <= len(text) <= 750 and text not in paragraphs:
            paragraphs.append(text)
    if not paragraphs:
        return ""
    checks = re.compile(
        r"人工|审批|校验|复核|核对|确认|追问|不代表|演示|局限|例外|错误|返工|耗时|实测|"
        r"\b(?:review|approval|human|manual|exceptions?|errors?|limitations?|verify|"
        r"verified|validation|production|minutes?|hours?|compared|measured)\b", re.I,
    )
    # Retain the introduction and rank the remaining paragraphs, then restore original order.
    priority = sorted(range(len(paragraphs)), key=lambda i: (
        i == 0, bool(checks.search(paragraphs[i])),
        bool(re.search(r"\d+(?:[,.]\d+)?\s*(?:%|小时|分钟|hours?|minutes?)", paragraphs[i])),
    ), reverse=True)
    selected, remaining = [], 1400
    for index in priority:
        size = len(paragraphs[index]) + 1
        if size <= remaining:
            selected.append(index)
            remaining -= size
    text = "\n".join(paragraphs[i] for i in sorted(selected))
    return text if len(text) >= 120 else ""


def _parse_rss(xml_text: str, *, include_body: bool = False) -> list[dict[str, Any]]:
    root = ET.fromstring(xml_text)
    items = []
    nodes = root.findall(".//item")
    if not nodes:
        nodes = root.findall(".//{*}entry")
    for node in nodes:
        items.append({
            "title": _node_text(node, "title"),
            "url": _node_link(node),
            "summary": _strip_html(
                _node_text(node, "description")
                or _node_text(node, "content")
                or _node_text(node, "summary")
            ),
            "published_at": _node_text(node, "pubDate") or _node_text(node, "published"),
            "metadata": {"updated_at": _normalize_date(_node_text(node, "updated"))},
            "author": _node_text(node, "author") or None,
            **({"article_html": _node_text(node, "encoded")} if include_body else {}),
        })
    return items


def _follow_builders_items(feeds: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Flatten Follow Builders' X, podcast, and blog feeds into source items."""
    items: list[dict[str, Any]] = []

    for builder in (feeds.get("x") or {}).get("x", []):
        name = str(builder.get("name") or builder.get("handle") or "AI builder").strip()
        handle = str(builder.get("handle") or "").strip()
        bio = _compact_feed_text(builder.get("bio"), 220)
        for tweet in builder.get("tweets") or []:
            text = _compact_feed_text(tweet.get("text"), 420)
            url = str(tweet.get("url") or "").strip()
            if not text or not _valid_http_url(url):
                continue
            summary = f"{name} (@{handle})：{text}" if handle else f"{name}：{text}"
            if bio:
                summary += f"｜作者简介：{bio}"
            items.append({
                "title": f"{name}：{text[:110]}",
                "url": url,
                "summary": summary,
                "published_at": tweet.get("createdAt"),
                "likes": tweet.get("likes"),
                "retweets": tweet.get("retweets"),
                "replies": tweet.get("replies"),
            })

    for podcast in (feeds.get("podcasts") or {}).get("podcasts", []):
        name = str(podcast.get("name") or "AI 播客").strip()
        title = str(podcast.get("title") or "").strip()
        url = str(podcast.get("url") or "").strip()
        if not title or not _valid_http_url(url):
            continue
        transcript = _compact_feed_text(podcast.get("transcript"), 1200)
        items.append({
            "title": f"{name}：{title}",
            "url": url,
            "summary": transcript,
            "published_at": podcast.get("publishedAt"),
        })

    for blog in (feeds.get("blogs") or {}).get("blogs", []):
        title = str(blog.get("title") or blog.get("name") or "").strip()
        url = str(blog.get("url") or blog.get("link") or "").strip()
        if not title or not _valid_http_url(url):
            continue
        items.append({
            "title": title,
            "url": url,
            "summary": _compact_feed_text(
                blog.get("summary") or blog.get("description"),
                800,
            ),
            "published_at": blog.get("publishedAt") or blog.get("published_at"),
        })

    items.sort(
        key=lambda item: _normalize_date(item.get("published_at")) or "",
        reverse=True,
    )
    return items


def _compact_feed_text(value: Any, limit: int) -> str:
    text = " ".join(str(value or "").split())
    if len(text) <= limit:
        return text
    return text[: max(1, limit - 1)].rstrip() + "…"


def _parse_sitemap_dates(xml_text: str) -> dict[str, str]:
    root = ET.fromstring(xml_text)
    dates = {}
    for node in root.findall(".//{*}url"):
        location = node.findtext("{*}loc")
        modified = node.findtext("{*}lastmod")
        if location and "/news/" in location:
            dates[location.strip()] = (modified or "").strip()
    return dates


def _node_text(node: ET.Element, name: str) -> str:
    child = node.find(name)
    if child is None:
        child = node.find(f"{{*}}{name}")
    return (child.text or "").strip() if child is not None else ""


def _node_link(node: ET.Element) -> str:
    child = node.find("link")
    if child is None:
        child = node.find("{*}link")
    if child is None:
        return ""
    return (child.get("href") or child.text or "").strip()


def _strip_html(value: str) -> str:
    if not value:
        return ""
    text = BeautifulSoup(html.unescape(value), "html.parser").get_text(" ")
    return " ".join(text.split())


def _normalize_date(value: Any) -> str | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        parsed = value
    else:
        text = str(value).strip()
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            return text
        try:
            parsed = parsedate_to_datetime(text)
        except (TypeError, ValueError, OverflowError):
            try:
                parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
            except ValueError:
                return text if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text) else None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.isoformat()


def _epoch_date(value: Any) -> str | None:
    try:
        return datetime.fromtimestamp(float(value), timezone.utc).isoformat()
    except (TypeError, ValueError, OSError):
        return None


def _milliseconds_date(value: Any) -> str | None:
    try:
        return datetime.fromtimestamp(
            float(value) / 1000,
            timezone.utc,
        ).isoformat()
    except (TypeError, ValueError, OSError):
        return None


def _chinese_count(value: Any) -> int:
    if value is None:
        return 0
    text = str(value).strip().replace(",", "")
    try:
        if text.endswith("万"):
            return int(float(text[:-1]) * 10_000)
        if text.endswith("亿"):
            return int(float(text[:-1]) * 100_000_000)
        return int(float(text))
    except (TypeError, ValueError):
        return 0


def _valid_http_url(url: str) -> bool:
    parsed = urlsplit(url)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def _canonical_url(url: str) -> str:
    parsed = urlsplit(url)
    params = [
        (key, value)
        for key, value in parse_qsl(parsed.query, keep_blank_values=True)
        if not key.lower().startswith("utm_")
    ]
    return urlunsplit((
        parsed.scheme.lower(),
        parsed.netloc.lower().removeprefix("www."),
        parsed.path.rstrip("/"),
        urlencode(params),
        "",
    ))
