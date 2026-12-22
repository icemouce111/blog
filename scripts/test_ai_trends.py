import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from scripts.ai_trends import (
    refresh_trends,
    should_refresh,
    validate_insight_sources,
)


class AiTrendRefreshTest(unittest.TestCase):
    def test_window_thresholds_and_cadence(self):
        self.assertFalse(should_refresh("week", coverage_count=3, age_days=30))
        self.assertTrue(should_refresh("week", coverage_count=4, age_days=1))
        self.assertFalse(should_refresh("month", coverage_count=13, age_days=30))
        self.assertTrue(should_refresh("month", coverage_count=14, age_days=7))
        self.assertTrue(should_refresh("year", coverage_count=60, age_days=30))

    def test_rejects_sources_outside_archive_whitelist(self):
        allowed = {"https://example.com/known"}
        candidate = {
            "sources": [{"title": "Unknown", "url": "https://example.com/invented"}]
        }

        self.assertFalse(validate_insight_sources(candidate, allowed))

    def test_accepts_nonempty_sources_from_archive_whitelist(self):
        allowed = {"https://example.com/known"}
        candidate = {
            "sources": [{"title": "Known", "url": "https://example.com/known"}]
        }

        self.assertTrue(validate_insight_sources(candidate, allowed))

    def test_refreshes_eligible_window_with_archive_sources(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            content = root / "content"
            content.mkdir()
            for day in range(26, 30):
                (content / f"2026-06-{day}.md").write_text(
                    f"---\nevidence: https://example.com/internal\n---\n"
                    f"### GitHub Trending\n- **Popular** [repo](https://github.com/owner/repo)\n"
                    f"### OpenAI\n- **客户案例** 团队用表格复核每一条记录 [来源](https://example.com/{day})\n",
                    encoding="utf-8",
                )
            snapshot = root / "trends.json"
            snapshot.write_text(json.dumps({
                "windows": [{
                    "window": "week",
                    "updatedAt": "2026-06-20T00:00:00+00:00",
                }]
            }), encoding="utf-8")
            output = {
                "insights": [{
                    "title": f"趋势 {index}",
                    "summary": "有档案来源支持的应用趋势判断。",
                    "sources": [{
                        "id": key,
                        "quote": "用表格复核每一条记录",
                        "fact": "团队用表格复核记录。",
                    } for key in ("A3", "B1")],
                } for index in range(1, 4)]
            }

            prompts = []
            changed = refresh_trends(
                content,
                snapshot,
                lambda prompt: prompts.append(prompt) or json.dumps(output, ensure_ascii=False),
                now=datetime(2026, 6, 29, 12, tzinfo=timezone.utc),
            )
            saved = json.loads(snapshot.read_text(encoding="utf-8"))

            self.assertTrue(changed)
            self.assertNotIn("github.com", prompts[0])
            self.assertNotIn("example.com/internal", prompts[0])
            self.assertEqual(len(saved["windows"][0]["insights"]), 1)
            self.assertEqual(saved["windows"][0]["mode"], "generated")
            self.assertEqual(saved["windows"][0]["coverageCount"], 4)
            self.assertEqual(
                saved["windows"][0]["insights"][0]["sources"][1]["publishedAt"],
                "2026-06-29",
            )

    def test_rejects_one_day_and_misquoted_comparisons(self):
        from scripts.ai_trends import _validated_insights
        inputs = {
            "https://one.example/a": {"date": "2026-06-28", "title": "收录一", "text": "团队用表格复核每一条记录"},
            "https://two.example/b": {"date": "2026-06-29", "title": "收录二", "text": "保留每行原始记录再分类"},
        }
        sources = [{"id": key, "quote": item["text"], "fact": item["text"]}
                   for key, item in zip(("A1", "B1"), inputs.values())]
        def check(window):
            raw = json.dumps({"insights": [{"title": "谁复核？", "summary": "两种复核做法。", "sources": sources}]})
            return _validated_insights(raw, inputs, window)
        self.assertTrue(check("week"))
        sources.reverse()
        self.assertTrue(check("week"))
        sources.reverse()
        self.assertFalse(check("month"))
        sources[1]["quote"] = "团队用表格复核每一条记录"
        self.assertFalse(check("week"))
        sources.pop()
        self.assertFalse(check("week"))

    def test_pairing_and_numbers_stay_with_their_own_task_and_source(self):
        from scripts.ai_trends import build_prompt, _validated_insights
        inputs = {
            "https://one.example/mail": {"date": "2026-06-20", "title": "Mail", "text": "Teams organize inboxes."},
            "https://one.example/expenses": {"date": "2026-06-19", "title": "Cash", "text": "Reconcile cash in 30% less time."},
            "https://two.example/mail": {"date": "2026-06-29", "title": "归档", "text": "团队将发件记录用于邮件归档。"},
            "https://two.example/receipts": {"date": "2026-06-29", "title": "收据", "text": "员工提交报销前先检查收据。"},
        }
        first, second, third, fourth = inputs.values()
        refs = [{"id": "A2", "quote": second["text"], "fact": "甲报告对账时间缩短了 30%。"},
                {"id": "B2", "quote": fourth["text"], "fact": "乙要求员工核对收据。"}]

        def check():
            raw = json.dumps({"insights": [{"title": "谁来核对？", "summary": "下次记录返工次数。", "sources": refs}]})
            return _validated_insights(raw, inputs, "month")

        self.assertEqual(check()[0]["summary"], "甲报告对账时间缩短了 30%。乙要求员工核对收据。下次记录返工次数。")
        refs[1]["fact"] = "乙报告耗时减少 30%。"
        self.assertFalse(check())
        refs[1] = {"id": "B1", "quote": third["text"], "fact": "乙改了邮件归档步骤。"}
        self.assertFalse(check())
        refs[0] = {"id": "A1", "quote": first["text"], "fact": "甲整理收件箱。"}
        self.assertTrue(check())
        first["text"] += " They also publish menus."
        refs[0] = {"id": "A1", "quote": "They also publish menus.", "fact": "甲公布菜单。"}
        self.assertFalse(check())
        self.assertIsNone(build_prompt("month", {"older": first, "newer": fourth}))

    def test_matching_task_subtitles_allow_new_subjects_outside_vocabulary(self):
        from scripts.ai_trends import build_prompt, collect_materials
        with tempfile.TemporaryDirectory() as directory:
            issues = []
            for day in (2, 19):
                article = Path(directory) / f"{day}.md"
                article.write_text(f"## 01 面料实操 · 布匹色差检查\n\n"
                                   f"   **案例 · 车间** 复核样布\n\n"
                                   f"   工人做布匹色差检查时核对样布。\n\n"
                                   f"   [记录](https://example.org/{day})\n\n   **行动** 再看一次\n"
                                   f"### OpenAI\n- **AI 如何加快对账** 团队使用工具修改菜单定价 [来源](https://example.org/menu{day})\n")
                issues.append((datetime(2026, 6, day).date(), article))
            materials = collect_materials(issues)
            self.assertNotIn("对账", materials["https://example.org/menu2"]["text"])
            prompt = build_prompt("month", materials)
            self.assertIn("布匹色差检查", prompt)
            self.assertNotIn("再看一次", prompt)
            self.assertNotIn("菜单", prompt)

    def test_preserves_snapshot_when_generated_sources_are_unknown(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            content = root / "content"
            content.mkdir()
            for day in range(26, 30):
                (content / f"2026-06-{day}.md").write_text(
                    f"---\nevidence: https://example.com/internal\n---\n"
                    f"### GitHub Trending\n- **Popular** [repo](https://github.com/owner/repo)\n"
                    f"### OpenAI\n- **客户案例** 团队用表格复核每一条记录 [来源](https://example.com/{day})\n",
                    encoding="utf-8",
                )
            snapshot = root / "trends.json"
            original = {
                "windows": [{
                    "window": "week",
                    "updatedAt": "2026-06-20T00:00:00+00:00",
                    "insights": [],
                }]
            }
            snapshot.write_text(json.dumps(original), encoding="utf-8")
            output = {
                "insights": [{
                    "title": f"趋势 {index}",
                    "summary": "来源不在白名单。",
                    "sources": [{
                        "title": "Unknown",
                        "url": "https://example.com/invented",
                    }],
                } for index in range(1, 4)]
            }

            changed = refresh_trends(
                content,
                snapshot,
                lambda _prompt: json.dumps(output),
                now=datetime(2026, 6, 29, 12, tzinfo=timezone.utc),
            )

            self.assertFalse(changed)
            self.assertEqual(
                json.loads(snapshot.read_text(encoding="utf-8")),
                original,
            )


if __name__ == "__main__":
    unittest.main()
