import unittest
from datetime import date

from scripts.ai_daily_quality import (
    QualityMode,
    build_signal_fallback,
    filter_usable_items,
    validate_report,
    validate_repair_or_fallback,
)
from scripts.ai_daily_sources import (
    SourceItem,
    SourceResult,
    SourceStatus,
    SourceTier,
)


def official_item(**overrides):
    values = {
        "source": "OpenAI",
        "title": "OpenAI 发布新模型",
        "url": "https://openai.com/index/new-model",
        "summary": "官方发布说明。",
        "published_at": "2026-06-30",
        "source_tier": SourceTier.OFFICIAL,
    }
    values.update(overrides)
    return SourceItem(**values)


def community_item(**overrides):
    values = {
        "source": "Linux.do",
        "title": "社区讨论 AI 工具",
        "url": "https://linux.do/t/topic/123",
        "summary": "用户分享使用体验。",
        "published_at": "2026-06-30",
        "source_tier": SourceTier.COMMUNITY,
    }
    values.update(overrides)
    return SourceItem(**values)


def result_for(*items):
    return {
        "OpenAI": SourceResult(
            "OpenAI",
            SourceStatus.ACTIVE,
            [item for item in items if item.source == "OpenAI"],
        ),
        "Linux.do": SourceResult(
            "Linux.do",
            SourceStatus.ACTIVE,
            [item for item in items if item.source == "Linux.do"],
        ),
    }


class ItemFilterTest(unittest.TestCase):
    def test_filters_stale_future_and_invalid_items_without_blocking_good_items(self):
        items = [
            official_item(),
            official_item(
                title="旧闻",
                url="https://openai.com/index/old",
                published_at="2026-04-01",
            ),
            official_item(
                title="未来消息",
                url="https://openai.com/index/future",
                published_at="2026-07-10",
            ),
            official_item(title="无链接", url=""),
        ]

        usable = filter_usable_items(items, date(2026, 7, 1))

        self.assertEqual([item.title for item in usable], ["OpenAI 发布新模型"])

    def test_can_require_published_at_for_story_sources(self):
        items = [
            official_item(published_at=None),
            official_item(
                title="有日期消息",
                url="https://openai.com/index/dated",
                published_at="2026-07-01",
            ),
        ]

        usable = filter_usable_items(
            items,
            date(2026, 7, 1),
            require_published_at=True,
        )

        self.assertEqual([item.title for item in usable], ["有日期消息"])

    def test_historical_mode_requires_a_verified_item_from_the_target_date(self):
        items = [
            official_item(published_at="2026-07-01"),
            official_item(
                title="前一天消息",
                url="https://openai.com/index/previous-day",
                published_at="2026-06-30",
            ),
            official_item(
                title="没有日期",
                url="https://openai.com/index/no-date",
                published_at=None,
            ),
        ]

        usable = filter_usable_items(
            items,
            date(2026, 7, 1),
            require_exact_date=True,
        )

        self.assertEqual([item.title for item in usable], ["OpenAI 发布新模型"])


class ReportValidationTest(unittest.TestCase):
    def test_application_needs_a_dated_story_and_nearby_case_link(self):
        item = official_item()
        draft = f"""## 01 表格实操

1. **怎样核对一列？**

   **判断** 先用练习数据。

   **案例 · 操作说明** 先保留原表

   [来源]({item.url})

   **行动 · 先试一次** 对照原表。

   **说明** 未提供效果数据。"""
        self.assertTrue(validate_report(draft, [item], application=True).valid)
        for metadata in ({"date_basis": "snapshot"}, {"signal_type": "opportunity"}, {"signal_type": "social"}):
            self.assertFalse(validate_report(draft, [official_item(metadata=metadata)], application=True).valid)
        misplaced = draft.replace(f"[来源]({item.url})", "") + f" [来源]({item.url})"
        self.assertFalse(validate_report(misplaced, [item], application=True).valid)

    def test_long_labels_do_not_reject_or_change_the_case(self):
        from scripts.ai_daily_quality import _format_application
        item = "1. **如何复核？**\n\n   **判断** 先比较表格。\n\n   **案例 · 办公室** 比对两列"
        draft = f"## 1 业务一线实操 · 表格核对\n\n{item}\n\n## 01 创作趋势\n\n{item}"
        expected = f"## 01 应用观察 · 业务一线实操 · 表格核对\n\n{item}\n\n## 02 创作趋势\n\n{item}"
        self.assertEqual(_format_application(draft), expected)
        self.assertEqual(_format_application(expected), expected)

    def test_trend_signal_must_be_described_as_a_trend(self):
        evidence = official_item(
            title="AI Agent 搜索数据",
            url="https://trends.google.com/trends/explore?q=AI+Agent",
            metadata={"signal_type": "trend"},
        )
        report = """## 01 📌 今日头条

1. **AI Agent 已成为主流产品**
   AI Agent 已成为主流产品。来源：https://trends.google.com/trends/explore?q=AI+Agent
"""

        validation = validate_report(report, [evidence])

        self.assertFalse(validation.valid)
        self.assertTrue(any("trend signal" in issue for issue in validation.issues))

    def test_opportunity_signal_must_include_action_context(self):
        evidence = official_item(
            source="AI Creator Opportunities",
            title="AI 创作者计划",
            url="https://example.com/opportunity",
            metadata={"signal_type": "opportunity"},
        )
        report = """## 01 📌 今日头条

1. **AI 创作者消息**
   这是一个重要变化。来源：https://example.com/opportunity
"""

        validation = validate_report(report, [evidence])

        self.assertFalse(validation.valid)
        self.assertTrue(any("opportunity context" in issue for issue in validation.issues))

    def test_rejects_urls_not_present_in_collected_evidence(self):
        report = """## 01 📌 今日头条

1. **OpenAI 发布新模型**
   官方发布新模型。来源：https://invented.example/news
"""
        validation = validate_report(report, [official_item()])

        self.assertFalse(validation.valid)
        self.assertIn("invented.example", validation.issues[0])

    def test_requires_attribution_for_community_only_claims(self):
        unattributed = """## 01 📌 今日头条

1. **AI 工具出现问题**
   AI 工具存在严重问题。来源：https://linux.do/t/topic/123
"""
        attributed = """## 01 📌 今日头条

1. **社区讨论 AI 工具问题**
   据 Linux.do 用户讨论，部分用户遇到问题。来源：https://linux.do/t/topic/123
"""

        self.assertFalse(validate_report(unattributed, [community_item()]).valid)
        self.assertTrue(validate_report(attributed, [community_item()]).valid)

    def test_rejects_unsupported_superlatives(self):
        report = """## 01 📌 今日头条

1. **OpenAI 发布新模型**
   这是当前最快的模型。来源：https://openai.com/index/new-model
"""

        validation = validate_report(report, [official_item()])

        self.assertFalse(validation.valid)
        self.assertTrue(any("最快" in issue for issue in validation.issues))

    def test_requires_a_collected_source_url_for_every_numbered_item(self):
        report = """## 01 📌 今日头条

1. **OpenAI 发布新模型**
   官方发布了新模型，但这里没有来源链接。
"""

        validation = validate_report(report, [official_item()])

        self.assertFalse(validation.valid)
        self.assertTrue(any("has no source URL" in issue for issue in validation.issues))

    def test_rejects_source_urls_reused_across_numbered_items(self):
        report = """## 01 📌 今日头条

1. **OpenAI 发布新模型**
   官方发布了新模型。来源：https://openai.com/index/new-model

## 02 🏗️ 技术趋势

1. **新模型带来技术趋势**
   同一发布再次被写成技术趋势。来源：https://openai.com/index/new-model
"""

        validation = validate_report(report, [official_item()])

        self.assertFalse(validation.valid)
        self.assertTrue(
            any("reused across numbered items" in issue for issue in validation.issues)
        )

    def test_allows_a_source_url_repeated_within_one_numbered_item(self):
        report = """## 01 📌 今日头条

1. **OpenAI 发布新模型**
   官方发布了新模型：https://openai.com/index/new-model
   详情仍见：https://openai.com/index/new-model
"""

        validation = validate_report(report, [official_item()])

        self.assertTrue(validation.valid)

    def test_cannot_borrow_a_reward_or_superlative_from_another_article(self):
        a = official_item(title="工具A新增导出", summary="工具A新增文件导出。")
        b = official_item(url="https://openai.com/activity-b", title="活动B",
                          summary="活动B最高奖励100元，是本活动唯一现金奖。")
        report = "## 01 今日变化\n\n1. **工具A**\n工具A提供100元奖励，是唯一现金奖。[来源](https://openai.com/index/new-model)\n"
        result = validate_report(report, [a, b])
        self.assertFalse(result.valid)
        self.assertTrue(any("100" in issue for issue in result.issues))

    def test_rejects_metrics_not_present_in_evidence(self):
        unsupported = """## 01 📌 今日头条

1. **搜索热度上升**
   关键词搜索量上涨 120%。来源：https://openai.com/index/new-model
"""
        supported = """## 01 📌 今日头条

1. **模型效率提升**
   官方材料称效率提升 25%。来源：https://openai.com/index/new-model
"""
        evidence = official_item(summary="官方材料称效率提升 25%。")

        self.assertFalse(validate_report(unsupported, [evidence]).valid)
        self.assertTrue(validate_report(supported, [evidence]).valid)

    def test_equivalent_counts_and_currency_amounts_preserve_units(self):
        cases = [
            ("10000次自然播放", "1 万次自然播放", True),
            ("现金奖励10000元", "现金奖励1万元", True),
            ("现金奖励100美元", "现金奖励100元", False),
            ("数据为50次播放", "奖励50%", False),
            ("数据为1000次播放", "数据为1万次播放", False),
        ]
        for source, claim, expected in cases:
            with self.subTest(source=source, claim=claim):
                report = "## 01 活动机会\n\n1. **创作计划**\n" + claim + "。来源：https://openai.com/index/new-model\n"
                self.assertEqual(validate_report(report, [official_item(summary=source)]).valid, expected)

    def test_rejects_claims_attributed_to_an_unavailable_source(self):
        report = """## 01 📌 今日头条

1. **搜索趋势**
   Google Trends 显示搜索热度上升。来源：https://openai.com/index/new-model
"""

        validation = validate_report(report, [official_item()])

        self.assertFalse(validation.valid)
        self.assertTrue(any("Google Trends" in issue for issue in validation.issues))

    def test_rejects_tracking_purpose_and_all_requests_without_evidence(self):
        report = """## 01 📌 今日头条

1. **工具标记所有请求**
   有开发者指出这些标记用于追踪和识别用户。来源：https://linux.do/t/topic/123
"""

        validation = validate_report(report, [community_item()])

        self.assertFalse(validation.valid)
        self.assertTrue(any("所有请求" in issue for issue in validation.issues))
        self.assertTrue(any("用于追踪和识别" in issue for issue in validation.issues))


class RepairFallbackTest(unittest.TestCase):
    def test_fallback_drops_off_topic_aggregator_items(self):
        relevant = SourceItem(
            source="Hacker News",
            title="Show HN: An AI agent for office work",
            url="https://example.com/ai-agent",
            published_at="2026-07-01",
            source_tier=SourceTier.AGGREGATOR,
        )
        off_topic = SourceItem(
            source="Hacker News",
            title="A new electric toothbrush",
            url="https://example.com/toothbrush",
            published_at="2026-07-01",
            source_tier=SourceTier.AGGREGATOR,
        )
        results = {
            "Hacker News": SourceResult(
                "Hacker News",
                SourceStatus.ACTIVE,
                [relevant, off_topic],
            )
        }

        fallback = build_signal_fallback(
            results,
            target_date=date(2026, 7, 1),
        )

        self.assertIn("AI agent", fallback)
        self.assertNotIn("toothbrush", fallback)

    def test_fallback_labels_trend_and_opportunity_signals(self):
        trend = official_item(
            source="Google Trends",
            title="AI Agent 搜索热度",
            url="https://trends.google.com/trends/explore?q=AI+Agent",
            published_at=None,
            metadata={"signal_type": "trend"},
        )
        opportunity = official_item(
            source="AI Creator Opportunities",
            title="AI 创作者计划",
            url="https://example.com/opportunity",
            published_at=None,
            metadata={"signal_type": "opportunity"},
        )
        results = {
            "Google Trends": SourceResult(
                "Google Trends",
                SourceStatus.ACTIVE,
                [trend],
            ),
            "AI Creator Opportunities": SourceResult(
                "AI Creator Opportunities",
                SourceStatus.ACTIVE,
                [opportunity],
            ),
        }

        fallback = build_signal_fallback(
            results,
            target_date=date(2026, 7, 1),
        )

        self.assertIn("趋势信号：AI Agent 搜索热度", fallback)
        self.assertIn("活动机会：AI 创作者计划", fallback)

    def test_duplicate_repair_prompt_requires_cross_item_deduplication(self):
        duplicate = """## 01 📌 今日头条

1. **OpenAI 发布新模型**
   官方发布了新模型。来源：https://openai.com/index/new-model

## 02 🏗️ 技术趋势

1. **新模型带来技术趋势**
   同一发布再次被写成技术趋势。来源：https://openai.com/index/new-model
"""
        repaired = """## 01 📌 今日头条

1. **OpenAI 发布新模型**
   官方发布了新模型。来源：https://openai.com/index/new-model
"""
        prompts = []

        result = validate_repair_or_fallback(
            duplicate,
            result_for(official_item()),
            target_date=date(2026, 7, 1),
            repair=lambda prompt: prompts.append(prompt) or repaired,
        )

        self.assertEqual(result.mode, QualityMode.REPAIRED)
        self.assertIn("同一来源 URL", prompts[0])

    def test_accepts_one_valid_repair(self):
        invalid = """## 01 📌 今日头条

1. **AI 工具问题**
   这是事实。来源：https://linux.do/t/topic/123
"""
        repaired = """## 01 📌 今日头条

1. **社区讨论 AI 工具**
   据 Linux.do 用户讨论，部分用户分享了使用体验。来源：https://linux.do/t/topic/123
"""
        calls = []

        result = validate_repair_or_fallback(
            invalid,
            result_for(community_item()),
            target_date=date(2026, 7, 1),
            repair=lambda prompt: calls.append(prompt) or repaired,
        )

        self.assertEqual(result.mode, QualityMode.REPAIRED)
        self.assertEqual(result.content, repaired)
        self.assertEqual(len(calls), 1)

    def test_falls_back_to_collected_links_when_repair_is_still_invalid(self):
        invalid = "No numbered sections. https://invented.example"

        result = validate_repair_or_fallback(
            invalid,
            result_for(official_item(), community_item()),
            target_date=date(2026, 7, 1),
            repair=lambda _prompt: invalid,
        )

        self.assertEqual(result.mode, QualityMode.FALLBACK)
        self.assertTrue(result.content.startswith("## 01 📡 今日来源速览"))
        self.assertIn("https://openai.com/index/new-model", result.content)
        self.assertIn("https://linux.do/t/topic/123", result.content)
        self.assertNotIn("invented.example", result.content)
        self.assertTrue(any("repair" in issue for issue in result.issues))
        # A source archive preserves the evidence but is deliberately not edited copy.
        self.assertFalse(
            validate_report(
                result.content,
                [official_item(), community_item()],
            ).valid
        )

    def test_prunes_unverifiable_repaired_items_before_fallback(self):
        invalid = "No numbered sections."
        repaired = """## 01 📌 今日头条

1. **有来源的消息**
   OpenAI 发布了新模型。来源：https://openai.com/index/new-model

2. **无来源预测**
   这项技术必然改变市场。

## 02 🎯 机会方向

1. **无依据机会**
   这是一个新机会。
"""

        result = validate_repair_or_fallback(
            invalid,
            result_for(official_item()),
            target_date=date(2026, 7, 1),
            repair=lambda _prompt: repaired,
        )

        self.assertEqual(result.mode, QualityMode.REPAIRED)
        self.assertIn("有来源的消息", result.content)
        self.assertNotIn("无来源预测", result.content)
        self.assertNotIn("机会方向", result.content)


if __name__ == "__main__":
    unittest.main()
