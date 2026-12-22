import importlib.util
import pathlib
import tempfile
import unittest
from datetime import date, datetime, timezone
from unittest.mock import patch

from scripts.ai_daily_sources import (
    SourceItem,
    SourceResult,
    SourceStatus,
    SourceTier,
)


MODULE_PATH = pathlib.Path(__file__).with_name("generate-ai-daily.py")
SPEC = importlib.util.spec_from_file_location("generate_ai_daily", MODULE_PATH)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class GenerateFallbackTest(unittest.TestCase):
    def test_fallback_uses_numbered_archive_and_source_subheadings(self):
        output = MODULE._generate_fallback({
            "Hacker News": [{
                "title": "A signal",
                "description": "A description",
                "url": "https://example.com/signal",
            }]
        })

        self.assertTrue(output.startswith("## 01 📡 今日来源速览"))
        self.assertIn("### Hacker News", output)
        self.assertNotIn("## 📊 Hacker News", output)
        self.assertIn("[链接](https://example.com/signal)", output)

    def test_empty_fallback_keeps_the_archive_contract(self):
        output = MODULE._generate_fallback({})

        self.assertTrue(output.startswith("## 01 📡 今日来源速览"))
        self.assertIn("### 系统状态", output)


class GenerateRssFeedTest(unittest.TestCase):
    def test_rss_uses_the_live_cc_domain(self):
        original_blog_dir = MODULE.BLOG_DIR
        original_content_dir = MODULE.CONTENT_DIR

        with tempfile.TemporaryDirectory() as temp_dir:
            root = pathlib.Path(temp_dir)
            content_dir = root / "src" / "content" / "ai-daily"
            content_dir.mkdir(parents=True)
            (root / "public").mkdir()
            (content_dir / "2026-06-29.md").write_text(
                """---
title: "AI 日报 - 2026年06月29日"
date: 2026-06-29
---

## 01 📌 今日头条

1. **今日信号**
""",
                encoding="utf-8",
            )

            try:
                MODULE.BLOG_DIR = root
                MODULE.CONTENT_DIR = content_dir
                MODULE.generate_rss_feed()
                rss = (root / "public" / "ai-daily.xml").read_text(encoding="utf-8")
            finally:
                MODULE.BLOG_DIR = original_blog_dir
                MODULE.CONTENT_DIR = original_content_dir

        self.assertIn("https://blog.icemouce.cc/ai-daily/2026-06-29", rss)
        self.assertNotIn("https://blog.icemouce.com", rss)

    def test_rss_is_idempotent_across_reruns(self):
        original_blog_dir = MODULE.BLOG_DIR
        original_content_dir = MODULE.CONTENT_DIR

        with tempfile.TemporaryDirectory() as temp_dir:
            root = pathlib.Path(temp_dir)
            content_dir = root / "src" / "content" / "ai-daily"
            content_dir.mkdir(parents=True)
            (root / "public").mkdir()
            (content_dir / "2026-07-01.md").write_text(
                """---
title: "AI 日报 - 2026年07月01日"
date: 2026-07-01
---

## 01 📌 今日头条
""",
                encoding="utf-8",
            )

            try:
                MODULE.BLOG_DIR = root
                MODULE.CONTENT_DIR = content_dir
                MODULE.generate_rss_feed(
                    generated_at=datetime(2026, 7, 1, 8, tzinfo=timezone.utc)
                )
                first = (root / "public" / "ai-daily.xml").read_text(
                    encoding="utf-8"
                )
                MODULE.generate_rss_feed(
                    generated_at=datetime(2026, 7, 2, 8, tzinfo=timezone.utc)
                )
                second = (root / "public" / "ai-daily.xml").read_text(
                    encoding="utf-8"
                )
            finally:
                MODULE.BLOG_DIR = original_blog_dir
                MODULE.CONTENT_DIR = original_content_dir

        self.assertEqual(first, second)


class CliContractTest(unittest.TestCase):
    def test_parses_generation_and_recovery_flags(self):
        args = MODULE.parse_args([
            "--generate-only",
            "--dry-run",
            "--force",
            "--date",
            "2026-07-01",
        ])

        self.assertTrue(args.generate_only)
        self.assertTrue(args.dry_run)
        self.assertTrue(args.force)
        self.assertEqual(args.date, "2026-07-01")

    def test_default_entrypoint_delegates_to_isolated_publisher(self):
        events = []

        class FakePublisher:
            def __init__(self, repo_root):
                events.append(("init", repo_root))

            def publish(self, date, *, force=False):
                events.append(("publish", date, force))
                return type(
                    "Result",
                    (),
                    {"status": "published", "commit_sha": "abc123"},
                )()

        code = MODULE.main(
            ["--date", "2026-07-01"],
            publisher_factory=FakePublisher,
            generation_runner=lambda _args: self.fail(
                "default mode must not generate in the shared checkout"
            ),
        )

        self.assertEqual(code, 0)
        self.assertEqual(events[-1], ("publish", "2026-07-01", False))

    def test_force_is_forwarded_to_the_isolated_publisher(self):
        calls = []

        class FakePublisher:
            def __init__(self, _repo_root):
                pass

            def publish(self, date, *, force=False):
                calls.append((date, force))
                return type(
                    "Result",
                    (),
                    {"status": "published", "commit_sha": "abc123"},
                )()

        code = MODULE.main(
            ["--date", "2026-07-01", "--force"],
            publisher_factory=FakePublisher,
        )

        self.assertEqual(code, 0)
        self.assertEqual(calls, [("2026-07-01", True)])

    def test_generate_only_runs_generation_without_publisher(self):
        calls = []

        code = MODULE.main(
            ["--generate-only", "--date", "2026-07-01"],
            publisher_factory=lambda _root: self.fail(
                "generate-only must not publish"
            ),
            generation_runner=lambda args: calls.append(args) or 0,
        )

        self.assertEqual(code, 0)
        self.assertEqual(calls[0].date, "2026-07-01")


class SourceRegistryContractTest(unittest.TestCase):
    def test_real_generation_archives_bindings_and_rerun_does_not_republish_the_story(self):
        import json
        item = SourceItem(source="OpenAI",title="AI工具新增导出",url="https://example.org/fresh",
                          summary="AI工具新增文件导出功能。",published_at="2026-07-01",source_tier=SourceTier.OFFICIAL)
        report = """## 01 办公实操 · 导出文件

1. **导出后怎么查漏行？**

   导出文件后，原来的记录还在吗？

   **判断** 先用练习数据核对。

   **案例 · 文件导出** 可导出文件

   AI工具新增文件导出功能。[来源](https://example.org/fresh)

   **行动 · 试一次** 导出一张虚构清单，逐行对照编号。

   **说明** 未给出错误率。
"""
        response = json.dumps({"items":[{"id":"1","supported":True,"citations":[
            {"url":item.url,"quote":item.summary}],"previousIds":[],"newInformation":""}]},ensure_ascii=False)
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            archive = root / 'src/content/ai-daily'
            args = MODULE.parse_args(['--generate-only','--date','2026-07-01'])
            with patch.object(MODULE,'BLOG_DIR',root), patch.object(MODULE,'CONTENT_DIR',archive), \
                 patch.object(MODULE,'CORE_SOURCES',{'OpenAI'}), \
                 patch.object(MODULE,'build_source_registry') as registry, \
                 patch.object(MODULE,'call_llm',return_value=report) as analyze, \
                 patch.object(MODULE,'call_evidence_audit',return_value=response) as audit, \
                 patch.object(MODULE,'_refresh_derived_artifacts'),patch.object(MODULE,'scan_files'):
                registry.return_value.fetch_all.return_value = {'OpenAI':SourceResult('OpenAI',SourceStatus.ACTIVE,[item])}
                self.assertEqual(MODULE._run_generation(args),0)
                raw = (archive / '2026-07-01.md').read_text()
                self.assertIn('evidence: {',raw)
                self.assertIn('format: application', raw)
                self.assertIn('AI 应用观察 · 导出后怎么查漏行？', raw)
                self.assertIn('**线索** 资料发布于 2026-07-01（北京时间）', raw)
                history = MODULE.read_history(archive,date(2026,7,2))
                self.assertEqual(history[0]['sources'][0]['url'],item.url)
                self.assertEqual(history[0]['quotes'],[item.summary])
                analyze.reset_mock();audit.reset_mock()
                args.date = '2026-07-02'
                registry.return_value.fetch_all.return_value = {'OpenAI':SourceResult('OpenAI',SourceStatus.ACTIVE,[item])}
                self.assertEqual(MODULE._run_generation(args),0)
                analyze.assert_not_called();audit.assert_not_called()
                next_report = (archive / '2026-07-02.md').read_text()
                self.assertIn('没有新增',next_report)
                self.assertNotIn(item.url,next_report)

    def test_historical_filter_does_not_use_a_future_revision_of_an_old_article(self):
        item = SourceItem('OpenAI','AI工具更新','https://example.org/old',published_at='2026-07-01',
                          metadata={'updated_at':'2026-07-02T04:00:00Z'})
        results = MODULE.filter_source_results({'OpenAI':SourceResult('OpenAI',SourceStatus.ACTIVE,[item])},
                                              date(2026,7,1),require_exact_date=True)
        self.assertEqual(results['OpenAI'].items,[])

    def test_registry_contains_legacy_and_new_sources(self):
        names = {
            adapter.name
            for adapter in MODULE.build_source_registry().adapters
        }

        self.assertEqual(
            names,
            {
                "应用原文",
                "亚马逊云科技中文博客",
                "AWS Machine Learning",
                "Microsoft Dynamics 365",
                "HubSpot 客服",
                "HubSpot 营销",
                "Zoom",
                "Google Workspace",
                "Microsoft 365",
                "Salesforce",
                "HuggingFace Papers",
                "OpenAI",
                "Anthropic",
                "GitHub Changelog",
                "Cloudflare Blog",
                "LangChain Blog",
                "Google Trends",
                "AI Creator Opportunities",
                "V2EX",
                "Linux.do",
                "Reddit",
                "Stack Overflow",
                "Medium AI",
                "DEV Community",
                "博客园",
                "AIHOT",
            },
        )

    def test_optional_sources_remain_implemented_but_are_not_in_default_registry(self):
        names = {
            adapter.name
            for adapter in MODULE.build_source_registry().adapters
        }

        self.assertNotIn("Hacker News", names)
        self.assertNotIn("GitHub Trending", names)
        self.assertNotIn("X/Twitter", names)
        self.assertNotIn("Follow Builders", names)

    def test_registry_marks_non_story_sources_for_the_agent(self):
        adapters = {
            adapter.name: adapter
            for adapter in MODULE.build_source_registry().adapters
        }

        self.assertEqual(adapters["Google Trends"].signal_type.value, "trend")
        self.assertEqual(
            adapters["AI Creator Opportunities"].signal_type.value,
            "opportunity",
        )

    def test_application_feed_uses_seven_shanghai_dates_without_loosening_news(self):
        dates = [None, "2026-06-24T15:59:59Z", "2026-06-24T16:00:00Z", "2026-07-01T16:00:00Z"]
        results = {
            source: SourceResult(source, SourceStatus.ACTIVE, [
                SourceItem(source, "工单复核", f"https://example.org/review/{index}",
                           published_at=published, source_tier=SourceTier.OFFICIAL)
                for index, published in enumerate(dates)
            ])
            for source in ("HubSpot 客服", "OpenAI")
        }
        with tempfile.TemporaryDirectory() as directory, patch.object(MODULE, "CONTENT_DIR", pathlib.Path(directory)):
            filtered = MODULE.filter_source_results(results, date(2026, 7, 1))
        self.assertEqual([item.published_at for item in filtered["HubSpot 客服"].items], [dates[2]])
        self.assertEqual(filtered["OpenAI"].items, [])

    def test_source_policy_limits_agent_input(self):
        results = {
            "OpenAI": SourceResult(
                "OpenAI",
                SourceStatus.ACTIVE,
                [
                    SourceItem(
                        source="OpenAI",
                        title=f"Story {index}",
                        url=f"https://openai.com/story-{index}",
                        published_at="2026-07-01",
                        source_tier=SourceTier.OFFICIAL,
                    )
                    for index in range(10)
                ],
            )
        }

        converted = MODULE.source_results_to_legacy(results)

        self.assertEqual(len(converted["OpenAI"]), 8)
        self.assertEqual(converted["OpenAI"][0]["signal_type"], "story")

    def test_editor_receives_suitable_verified_opportunities_only(self):
        # The pipeline contract, not the live data file, is under test here.
        # Production ai-opportunities.json refreshes daily, so a fixed
        # snapshot keeps these assertions deterministic while preserving
        # their original semantics: one fresh verified opportunity reaches
        # the editor; unverified, expired, and high-follower ones do not.
        snapshot = {
            "opportunities": [
                {
                    "id": "fixture-fluffy-fresh",
                    "title": "双十一毛茸茸节AI创作大赛",
                    "organizer": "抖音商城 × LibTV",
                    "type": "大赛",
                    "url": "https://www.liblib.tv/activity/fixture",
                    "verification": "official",
                    "verifiedAt": "2026-10-26",
                    "deadlineKind": "dated",
                    "deadline": "2026-11-15",
                    "deadlineText": "全程投稿截止2026-11-15",
                    "reward": "总奖池100,000元奖金",
                    "rewardTypes": ["cash"],
                    "requirements": "须用LibTV完成主要AI创作并公开画布",
                    "fit": "AI短视频与制作拆解主题可直接复用",
                },
                {
                    "id": "fixture-vibe-unverified",
                    "title": "Vibe 知识大赏",
                    "url": "https://creator.douyin.com/fixture",
                    "deadlineKind": "rolling",
                    "deadlineText": "官方未列统一截止",
                    "reward": "流量激励",
                    "rewardTypes": ["traffic"],
                    "requirements": "发布带话题内容",
                    "fit": "知识可视化主题",
                },
                {
                    "id": "fixture-xingtu-expired",
                    "title": "巨量星图短视频任务",
                    "url": "https://www.xingtu.cn/fixture",
                    "verification": "official",
                    "verifiedAt": "2026-10-26",
                    "deadlineKind": "dated",
                    "deadline": "2026-10-01",
                    "deadlineText": "已截止",
                    "reward": "任务激励",
                    "rewardTypes": ["cash"],
                    "requirements": "投稿短视频任务",
                    "fit": "商品展示主题",
                },
                {
                    "id": "fixture-skill-contest-high-followers",
                    "title": "Skill 创新赛",
                    "url": "https://developer.huaweicloud.com/fixture",
                    "verification": "official",
                    "verifiedAt": "2026-10-26",
                    "deadlineKind": "dated",
                    "deadline": "2026-11-24",
                    "deadlineText": "2026-11-24截止",
                    "reward": "赛程奖金",
                    "rewardTypes": ["cash"],
                    "requirements": "基于平台开发Skill",
                    "fit": "Skill工作流主题",
                    "minFollowers": 50000,
                },
            ]
        }
        items = MODULE.fetch_creator_opportunities(
            target_date=date(2026, 10, 30), snapshot=snapshot)
        titles = {item["title"] for item in items}
        self.assertTrue(any("毛茸茸" in title for title in titles))
        self.assertFalse(any("Vibe" in title or "星图" in title or "Skill 创新赛" in title for title in titles))
        self.assertTrue(all("参与门槛" in item["description"] for item in items))

    def test_final_report_still_refreshes_opportunities_before_returning(self):
        today = MODULE.datetime.now(MODULE.CST).date().isoformat()
        args = MODULE.parse_args(["--generate-only", "--date", today])
        with patch.object(MODULE, "refresh_opportunities") as refresh, \
             patch.object(MODULE, "_existing_report_is_final", return_value=True), \
             patch.object(MODULE, "_refresh_derived_artifacts"), \
             patch.object(MODULE, "scan_files") as scan:
            self.assertEqual(MODULE._run_generation(args), 0)
        refresh.assert_called_once_with(MODULE.BLOG_DIR, date.fromisoformat(today), dry_run=False, force=False)
        self.assertIn("src/data/ai-opportunities.json", scan.call_args.args[1])

    def test_news_rejects_old_articles_and_urls_already_published_yesterday(self):
        with tempfile.TemporaryDirectory() as directory:
            archive = pathlib.Path(directory)
            (archive / "2026-06-30.md").write_text(
                "---\ndate: 2026-06-30\n---\n## 01 今日变化\n1. **AI工具发布** [来源](https://openai.com/repeat)\n")
            items = [SourceItem(source="OpenAI", title=title, url=url,
                                summary="官方发布了AI工具。", published_at=published)
                     for title, url, published in [
                         ("AI工具发布", "https://openai.com/repeat", "2026-06-30"),
                         ("一个月前旧文", "https://openai.com/old", "2026-06-01"),
                         ("AI新功能", "https://openai.com/new", "2026-07-01")]]
            with patch.object(MODULE, "CONTENT_DIR", archive):
                results = MODULE.filter_source_results(
                    {"OpenAI": SourceResult("OpenAI", SourceStatus.ACTIVE, items)}, date(2026, 7, 1))
            self.assertEqual([item.title for item in results["OpenAI"].items], ["AI新功能"])

    def test_filters_registered_results_before_llm_analysis(self):
        results = {
            "OpenAI": SourceResult(
                "OpenAI",
                SourceStatus.ACTIVE,
                [
                    SourceItem(
                        source="OpenAI",
                        title="Current",
                        url="https://openai.com/current",
                        published_at="2026-06-30",
                        source_tier=SourceTier.OFFICIAL,
                    ),
                    SourceItem(
                        source="OpenAI",
                        title="Future",
                        url="https://openai.com/future",
                        published_at="2026-07-10",
                        source_tier=SourceTier.OFFICIAL,
                    ),
                ],
            )
        }

        filtered = MODULE.filter_source_results(results, date(2026, 7, 1))

        self.assertEqual(
            [item.title for item in filtered["OpenAI"].items],
            ["Current"],
        )

    def test_story_sources_require_dates_but_trend_sources_can_be_undated(self):
        results = {
            "OpenAI": SourceResult(
                "OpenAI",
                SourceStatus.ACTIVE,
                [SourceItem(
                    source="OpenAI",
                    title="Undated story",
                    url="https://openai.com/undated",
                    source_tier=SourceTier.OFFICIAL,
                )],
            ),
            "Google Trends": SourceResult(
                "Google Trends",
                SourceStatus.ACTIVE,
                [SourceItem(
                    source="Google Trends",
                    title="AI Agent trend",
                    url="https://trends.google.com/trends/explore?q=AI+Agent",
                    source_tier=SourceTier.AGGREGATOR,
                    metadata={"signal_type": "trend"},
                )],
            ),
        }

        filtered = MODULE.filter_source_results(results, date(2026, 7, 1))

        self.assertEqual(filtered["OpenAI"].items, [])
        self.assertEqual(len(filtered["Google Trends"].items), 1)

    def test_historical_filter_drops_undated_and_nonmatching_evidence(self):
        results = {
            "Hacker News": SourceResult(
                "Hacker News",
                SourceStatus.ACTIVE,
                [
                    SourceItem(
                        source="Hacker News",
                        title="Target day",
                        url="https://example.com/target",
                        published_at="2026-07-01T08:00:00+08:00",
                    ),
                    SourceItem(
                        source="Hacker News",
                        title="Undated",
                        url="https://example.com/undated",
                    ),
                    SourceItem(
                        source="Hacker News",
                        title="Next day",
                        url="https://example.com/next-day",
                        published_at="2026-07-02T08:00:00+08:00",
                    ),
                ],
            )
        }

        filtered = MODULE.filter_source_results(
            results,
            date(2026, 7, 1),
            require_exact_date=True,
        )

        self.assertEqual(
            [item.title for item in filtered["Hacker News"].items],
            ["Target day"],
        )


class HistoricalFetcherTest(unittest.TestCase):
    def test_hacker_news_uses_a_date_bounded_archive_query(self):
        with patch.object(MODULE, "_fetch_json") as fetch_json:
            fetch_json.return_value = {
                "hits": [{
                    "objectID": "42",
                    "title": "Historical AI agent story",
                    "url": "https://example.com/story",
                    "points": 10,
                    "author": "alice",
                    "created_at": "2026-07-01T00:30:00Z",
                }]
            }

            items = MODULE.fetch_hackernews(
                n=2,
                target_date=date(2026, 7, 1),
            )

        self.assertIn("search_by_date", fetch_json.call_args.args[0])
        self.assertIn("numericFilters", fetch_json.call_args.args[0])
        self.assertEqual(items[0]["published_at"], "2026-07-01T00:30:00Z")

    def test_github_historical_search_uses_the_requested_date(self):
        with patch.object(MODULE, "_fetch_json") as fetch_json:
            fetch_json.return_value = {
                "items": [{
                    "full_name": "example/history",
                    "description": "Historical repository",
                    "stargazers_count": 12,
                    "html_url": "https://github.com/example/history",
                    "created_at": "2026-07-01T03:00:00Z",
                    "language": "Python",
                }]
            }

            items = MODULE.fetch_github_trending(
                target_date=date(2026, 7, 1),
            )

        self.assertIn("created%3A2026-07-01", fetch_json.call_args.args[0])
        self.assertEqual(items[0]["published_at"], "2026-07-01T03:00:00Z")


class AnalysisPromptContractTest(unittest.TestCase):
    def test_sections_have_no_minimum_quota_and_product_use_is_distinct_from_rewards(self):
        self.assertIn("栏目没有最低条数", MODULE.ANALYSIS_SYSTEM_PROMPT)
        self.assertIn("产品实践写具体场景与低成本验证，不包装成赚钱活动", MODULE.ANALYSIS_SYSTEM_PROMPT)

    def test_forbids_reusing_the_same_event_across_sections(self):
        self.assertIn(
            "同一事件只能出现在一个板块",
            MODULE.ANALYSIS_SYSTEM_PROMPT,
        )

    def test_raw_data_exposes_fixed_signal_type_to_agent(self):
        raw = MODULE.format_raw_data({
            "Google Trends": [{
                "title": "AI Agent 搜索热度",
                "url": "https://trends.google.com/trends/explore?q=AI+Agent",
                "description": "7 日趋势",
                "source_tier": "aggregator",
                "signal_type": "trend",
                "date_basis": "rolling",
            }],
        })

        self.assertIn("=== Google Trends [aggregator/trend/rolling] ===", raw)


class MarkdownDateTest(unittest.TestCase):
    def test_historical_generation_uses_requested_date(self):
        generated = datetime(2026, 7, 2, 1, 30, tzinfo=timezone.utc)

        markdown = MODULE.generate_markdown(
            "## 01 📌 今日头条\n",
            "2026-07-01",
            generated_at=generated,
        )

        self.assertIn('title: "AI 应用观察 · 来源速览 - 2026年07月01日"', markdown)
        self.assertIn("date: 2026-07-01", markdown)


if __name__ == "__main__":
    unittest.main()
