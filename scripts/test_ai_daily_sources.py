import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from scripts.ai_daily_sources import (
    AnthropicNewsSource,
    ApplicationNotesSource,
    CallableSource,
    FollowBuildersSource,
    LinuxDoSource,
    OpenAINewsSource,
    OfficialRssSource,
    RedditSource,
    SourceContext,
    SourceRegistry,
    SourceResult,
    SourceStatus,
    SignalType,
    SourceTier,
    XiaohongshuSource,
    XSource,
)


class FakeTransport:
    def __init__(self):
        self.text = {}
        self.json = {}
        self.posts = {}
        self.calls = []

    def get_text(self, url, *, headers=None, timeout=20):
        self.calls.append(("text", url, headers))
        value = self.text[url]
        if isinstance(value, Exception):
            raise value
        return value

    def get_json(self, url, *, headers=None, timeout=20):
        self.calls.append(("json", url, headers))
        value = self.json[url]
        if isinstance(value, Exception):
            raise value
        return value

    def post_json(self, url, payload, *, headers=None, timeout=20):
        self.calls.append(("post", url, payload))
        value = self.posts[url]
        if isinstance(value, Exception):
            raise value
        return value


def context(*, historical=False, **env):
    return SourceContext(
        target_date=date(2026, 7, 1),
        limit=10,
        env=env,
        historical=historical,
    )


class ApplicationNotesTest(unittest.TestCase):
    def test_dated_primary_notes_skip_rankings_and_outdated_material(self):
        source = ApplicationNotesSource()
        note = {
            "title": "表格复核流程", "publisher": "示例机构", "url": "https://example.org/review",
            "kind": "操作说明", "published_at": "2026-12-16",
            "summary": "在表格的空白列中写入分类建议，原始描述保留在旁边，复核人员逐行核对出处。该文只说明操作步骤，没有披露使用人数或复核耗时。",
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "notes.json"
            path.write_text(json.dumps({"date": "2026-12-22", "items": [
                note, dict(note, summary="标题而已"), dict(note, url="https://github.com/user/repo"),
                dict(note, published_at="2026-12-15"), dict(note, published_at="2026-12-23"),
            ]}))
            env = {"AI_APPLICATION_FILE": str(path)}
            day = date(2026, 12, 22)
            result = source.fetch(SourceContext(day, env=env))
            self.assertEqual([item.author for item in result.items], ["示例机构"])
            self.assertEqual(result.items[0].metadata["material_kind"], "application_notes")
            self.assertIn("操作说明", result.items[0].summary)
            self.assertEqual(source.fetch(SourceContext(day, env=env, historical=True)).status, SourceStatus.SKIPPED)
            self.assertEqual(source.fetch(SourceContext(date(2026, 12, 23), env=env)).status, SourceStatus.FAILED)
            self.assertEqual(source.fetch(SourceContext(day, env={})).status, SourceStatus.SKIPPED)


class OfficialSourceTest(unittest.TestCase):
    def test_publisher_excerpt_keeps_checks_and_limits_from_embedded_text_only(self):
        transport = FakeTransport()
        feed_url = "https://example.org/feed"
        first = "报销演示中，财务人员先查看票据上的金额和日期，再把建议的分类逐项同原始记录进行核对。"
        review = "最终提交前仍需人工复核。如果无法确认对应关系，报销人要把原始资料退回去重新填写。"
        filler = "".join(f"<p>{n} {'背景资料' * 60}</p>" for n in range(10))
        transport.text[feed_url] = f"""<rss xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel>
          <item><title>报销演示</title><link>https://example.org/demo</link><description>内容提要</description>
            <content:encoded><![CDATA[<p>{first}</p>{filler}<p>{review}</p>
            <pre><p>{'代码示例' * 10}</p></pre><aside><p>{'订阅广告' * 10}</p></aside>]]></content:encoded>
          </item>
          <item><title>报销助手</title><link>https://example.org/teaser</link><description>仅有短讯</description>
            <content:encoded><![CDATA[<p>点击阅读全文</p>]]></content:encoded>
          </item>
        </channel></rss>"""
        source = OfficialRssSource("Publisher", feed_url, keywords=("报销",), transport=transport, read_article=True)
        full, short = source.fetch(context()).items
        self.assertEqual([call[1] for call in transport.calls], [feed_url])
        self.assertEqual(full.metadata["material_kind"], "publisher_excerpt")
        self.assertTrue(full.summary.startswith(first))
        self.assertTrue(full.summary.endswith(review))
        self.assertLessEqual(len(full.summary), 1400)
        self.assertNotRegex(full.summary, "代码示例|订阅广告")
        self.assertEqual(short.summary, "仅有短讯")
        self.assertNotIn("material_kind", short.metadata)
        for options in ({}, {"read_article": True, "tier": SourceTier.COMMUNITY}):
            item = OfficialRssSource("Other", feed_url, transport=transport, **options).fetch(context()).items[0]
            self.assertEqual(item.summary, "内容提要")
            self.assertNotIn("material_kind", item.metadata)

    def test_official_rss_filters_to_selected_topics(self):
        transport = FakeTransport()
        feed_url = "https://example.com/feed.xml"
        transport.text[feed_url] = """<?xml version="1.0"?>
        <rss><channel>
          <item><title>Agent memory patterns</title><link>https://example.com/agent</link></item>
          <item><title>Office renovation</title><link>https://example.com/office</link></item>
        </channel></rss>"""

        result = OfficialRssSource(
            "Example Official",
            feed_url,
            keywords=("agent",),
            transport=transport,
        ).fetch(context())

        self.assertEqual(result.status, SourceStatus.ACTIVE)
        self.assertEqual([item.title for item in result.items], ["Agent memory patterns"])
        self.assertEqual(result.items[0].source_tier, SourceTier.OFFICIAL)

    def test_atom_update_time_is_not_promoted_to_publication_time(self):
        transport = FakeTransport()
        feed_url = "https://example.com/atom.xml"
        transport.text[feed_url] = """<?xml version="1.0"?>
        <feed xmlns="http://www.w3.org/2005/Atom">
          <entry>
            <title>AI developer question</title>
            <link href="https://example.com/questions/1"/>
            <summary>How do I use an LLM?</summary>
            <updated>2026-07-01T12:00:00Z</updated>
          </entry>
        </feed>"""

        result = OfficialRssSource(
            "Stack Overflow",
            feed_url,
            keywords=("AI",),
            tier=SourceTier.COMMUNITY,
            signal_type=SignalType.SOCIAL,
            transport=transport,
        ).fetch(context())

        self.assertEqual(result.status, SourceStatus.ACTIVE)
        self.assertEqual(result.items[0].url, "https://example.com/questions/1")
        self.assertIsNone(result.items[0].published_at)
        self.assertEqual(result.items[0].metadata["updated_at"], "2026-07-01T12:00:00+00:00")
        self.assertEqual(result.items[0].source_tier, SourceTier.COMMUNITY)
        self.assertEqual(result.signal_type, SignalType.SOCIAL)

    def test_openai_rss_produces_official_items(self):
        transport = FakeTransport()
        transport.text["https://openai.com/news/rss.xml"] = """<?xml version="1.0"?>
        <rss><channel><item>
          <title>New OpenAI release</title>
          <link>https://openai.com/index/new-release/</link>
          <description>Release details.</description>
          <pubDate>Tue, 30 Jun 2026 12:00:00 GMT</pubDate>
        </item></channel></rss>"""

        result = OpenAINewsSource(transport).fetch(context())

        self.assertEqual(result.status, SourceStatus.ACTIVE)
        self.assertEqual(result.items[0].source, "OpenAI")
        self.assertEqual(result.items[0].source_tier, SourceTier.OFFICIAL)
        self.assertEqual(result.items[0].published_at, "2026-06-30T12:00:00+00:00")

    def test_anthropic_uses_newsroom_links_and_sitemap_dates(self):
        transport = FakeTransport()
        transport.text["https://www.anthropic.com/sitemap.xml"] = """<?xml version="1.0"?>
        <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
          <url><loc>https://www.anthropic.com/news/sonnet-5</loc>
          <lastmod>2026-06-30</lastmod></url>
        </urlset>"""
        transport.text["https://www.anthropic.com/news"] = """
        <html><body><a href="/news/sonnet-5">
          Product Jun 30, 2026
          <h4>Introducing Claude Sonnet 5</h4>
          <p>Agentic model release details.</p>
        </a></body></html>
        """

        result = AnthropicNewsSource(transport).fetch(context())

        self.assertEqual(result.status, SourceStatus.ACTIVE)
        self.assertEqual(result.items[0].title, "Introducing Claude Sonnet 5")
        self.assertEqual(result.items[0].summary, "Agentic model release details.")
        self.assertEqual(result.items[0].published_at, "2026-06-30")
        self.assertEqual(result.items[0].source_tier, SourceTier.OFFICIAL)


class FollowBuildersSourceTest(unittest.TestCase):
    def test_flattens_builder_and_podcast_feeds(self):
        transport = FakeTransport()
        urls = FollowBuildersSource.feed_urls
        transport.text[urls["x"]] = json.dumps({
            "x": [{
                "name": "Builder One",
                "handle": "builderone",
                "bio": "Builds AI products",
                "tweets": [{
                    "text": "A useful agent workflow",
                    "url": "https://x.com/builderone/status/1",
                    "createdAt": "2026-07-01T10:00:00Z",
                    "likes": 3,
                }],
            }],
        })
        transport.text[urls["podcasts"]] = json.dumps({
            "podcasts": [{
                "name": "AI Podcast",
                "title": "Building agents",
                "url": "https://youtube.com/@ai-podcast/videos",
                "publishedAt": "2026-07-01T09:00:00Z",
                "transcript": "A transcript excerpt",
            }],
        })
        transport.text[urls["blogs"]] = json.dumps({"blogs": []})

        result = FollowBuildersSource(transport).fetch(context(limit=10))

        self.assertEqual(result.status, SourceStatus.ACTIVE)
        self.assertEqual(result.source, "Follow Builders")
        self.assertEqual(len(result.items), 2)
        self.assertIn("Builder One", result.items[0].title)
        self.assertIn("A transcript excerpt", result.items[1].summary)

    def test_historical_runs_are_skipped(self):
        result = FollowBuildersSource(FakeTransport()).fetch(context(historical=True))

        self.assertEqual(result.status, SourceStatus.SKIPPED)


class CommunitySourceTest(unittest.TestCase):
    def test_linuxdo_parses_discourse_rss(self):
        transport = FakeTransport()
        transport.text["https://linux.do/latest.rss"] = """<?xml version="1.0"?>
        <rss><channel><item>
          <title>AI 工具讨论</title>
          <link>https://linux.do/t/topic/123</link>
          <description><![CDATA[<p>社区讨论内容</p>]]></description>
          <pubDate>Tue, 30 Jun 2026 10:00:00 GMT</pubDate>
        </item></channel></rss>"""

        result = LinuxDoSource(transport).fetch(context())

        self.assertEqual(result.status, SourceStatus.ACTIVE)
        self.assertEqual(result.items[0].source, "Linux.do")
        self.assertEqual(result.items[0].source_tier, SourceTier.COMMUNITY)

    def test_reddit_uses_public_json_before_browser_fallback(self):
        transport = FakeTransport()
        url = "https://www.reddit.com/r/MachineLearning/hot.json?limit=10"
        transport.json[url] = {
            "data": {
                "children": [{
                    "data": {
                        "id": "abc",
                        "title": "A useful AI thread",
                        "permalink": "/r/MachineLearning/comments/abc/thread/",
                        "selftext": "Details",
                        "author": "researcher",
                        "created_utc": 1782813600,
                        "score": 100,
                        "num_comments": 20,
                    }
                }]
            }
        }
        fallback_calls = []

        result = RedditSource(
            transport,
            subreddits=("MachineLearning",),
            fallback=lambda: fallback_calls.append(True) or [],
        ).fetch(context())

        self.assertEqual(result.status, SourceStatus.ACTIVE)
        self.assertEqual(result.items[0].engagement["score"], 100)
        self.assertEqual(fallback_calls, [])

    def test_x_prefers_official_api_and_degrades_to_browser(self):
        transport = FakeTransport()
        api_url = XSource.recent_search_url("AI OR LLM", 10)
        transport.json[api_url] = {
            "data": [{
                "id": "42",
                "text": "AI release details",
                "author_id": "u1",
                "created_at": "2026-06-30T09:00:00.000Z",
                "public_metrics": {
                    "like_count": 50,
                    "retweet_count": 5,
                    "reply_count": 3,
                    "quote_count": 1,
                },
            }],
            "includes": {"users": [{"id": "u1", "username": "builder"}]},
        }

        official = XSource(transport, query="AI OR LLM").fetch(
            context(X_BEARER_TOKEN="secret")
        )
        degraded = XSource(
            FakeTransport(),
            fallback=lambda: [{
                "text": "browser item",
                "url": "https://x.com/example/status/9",
                "author": "example",
            }],
        ).fetch(context())

        self.assertEqual(official.status, SourceStatus.ACTIVE)
        self.assertEqual(official.items[0].url, "https://x.com/builder/status/42")
        self.assertEqual(degraded.status, SourceStatus.DEGRADED)
        self.assertEqual(degraded.items[0].metadata["retrieval"], "browser-fallback")

    def test_xiaohongshu_prefers_logged_in_mcp_and_degrades_to_browser(self):
        transport = FakeTransport()
        base = "http://127.0.0.1:18060"
        transport.json[f"{base}/api/v1/login/status"] = {
            "data": {"is_logged_in": True}
        }
        transport.posts[f"{base}/api/v1/feeds/search"] = {
            "data": {
                "feeds": [{
                    "id": "note1",
                    "xsecToken": "token",
                    "noteCard": {
                        "displayTitle": "AI 笔记",
                        "desc": "体验记录",
                        "time": 1782813600000,
                        "user": {"nickname": "作者"},
                        "interactInfo": {
                            "likedCount": "1.2万",
                            "commentCount": "20",
                            "collectedCount": "300",
                        },
                    },
                }]
            }
        }

        official = XiaohongshuSource(transport).fetch(
            context(XIAOHONGSHU_API_BASE=base)
        )
        degraded = XiaohongshuSource(
            FakeTransport(),
            fallback=lambda: [{
                "title": "浏览器笔记",
                "url": "https://www.xiaohongshu.com/explore/browser",
            }],
        ).fetch(context())

        self.assertEqual(official.status, SourceStatus.ACTIVE)
        self.assertEqual(official.items[0].engagement["likes"], 12000)
        self.assertEqual(degraded.status, SourceStatus.DEGRADED)


class RegistryTest(unittest.TestCase):
    def test_callable_source_preserves_signal_type_for_editor(self):
        source = CallableSource(
            "Trends",
            SourceTier.AGGREGATOR,
            lambda _context: [{
                "title": "AI Agent 搜索趋势",
                "url": "https://trends.google.com/trends/explore?q=AI+Agent",
            }],
            signal_type=SignalType.TREND,
        )

        result = source.fetch(context())

        self.assertEqual(result.signal_type, SignalType.TREND)
        self.assertEqual(
            result.items[0].metadata["signal_type"],
            "trend",
        )

    def test_callable_source_receives_the_target_date_context(self):
        received = []
        source = CallableSource(
            "Legacy",
            SourceTier.COMMUNITY,
            lambda source_context: received.append(source_context) or [{
                "title": "Legacy item",
                "url": "https://example.com/legacy",
                "published_at": source_context.target_date.isoformat(),
            }],
        )

        result = source.fetch(context())

        self.assertEqual(received[0].target_date, date(2026, 7, 1))
        self.assertEqual(result.items[0].published_at, "2026-07-01")

    def test_historical_mode_skips_sources_without_an_archive(self):
        source = CallableSource(
            "Live ranking",
            SourceTier.AGGREGATOR,
            lambda _context: self.fail("live source must not be fetched"),
            supports_historical=False,
        )

        result = source.fetch(context(historical=True))

        self.assertEqual(result.status, SourceStatus.SKIPPED)
        self.assertIn("historical", result.error)

    def test_callable_source_preserves_legacy_engagement_fields(self):
        result = CallableSource(
            "Legacy",
            SourceTier.COMMUNITY,
            lambda _context: [{
                "title": "Legacy item",
                "url": "https://example.com/legacy",
                "score": 20,
                "comments": 4,
            }],
        ).fetch(context())

        self.assertEqual(
            result.items[0].engagement,
            {"score": 20, "comments": 4},
        )

    def test_registry_deduplicates_urls_and_preserves_source_status(self):
        duplicate_url = "https://example.com/item?utm_source=test"

        class First:
            name = "First"

            def fetch(self, _context):
                return SourceResult.from_dicts(
                    "First",
                    SourceTier.AGGREGATOR,
                    [{"title": "First title", "url": duplicate_url}],
                )

        class Second:
            name = "Second"

            def fetch(self, _context):
                return SourceResult.from_dicts(
                    "Second",
                    SourceTier.COMMUNITY,
                    [{"title": "Second title", "url": "https://example.com/item"}],
                )

        results = SourceRegistry([First(), Second()]).fetch_all(context())

        self.assertEqual(results["First"].status, SourceStatus.ACTIVE)
        self.assertEqual(results["Second"].status, SourceStatus.ACTIVE)
        self.assertEqual(sum(len(result.items) for result in results.values()), 1)


if __name__ == "__main__":
    unittest.main()
