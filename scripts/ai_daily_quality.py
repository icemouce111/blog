"""Automatic evidence validation and fail-soft report repair."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import Enum
from itertools import count
from typing import Callable, Iterable, Mapping
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

try:
    from scripts.ai_daily_evidence import review_evidence
    from scripts.ai_daily_sources import (
        APPLICATION_FEEDS,
        SourceItem,
        SourceResult,
        SourceTier,
    )
except ModuleNotFoundError:
    from ai_daily_evidence import review_evidence
    from ai_daily_sources import APPLICATION_FEEDS, SourceItem, SourceResult, SourceTier


URL_PATTERN = re.compile(r"https?://[^\s<>\])]+")
ATTRIBUTION_MARKERS = (
    "据",
    "社区",
    "用户",
    "开发者",
    "讨论",
    "帖子",
    "分享",
    "指出",
)
RESTRICTED_CLAIMS = (
    "最快",
    "全球第一",
    "行业第一",
    "明确的蓝海",
    "明确蓝海",
    "我断言",
    "我锁定",
    "必然成为",
    "唯一选择",
    "所有请求",
    "全部请求",
    "用于追踪和识别",
)
KNOWN_SOURCE_NAMES = (
    "AIHOT",
    "Hacker News",
    "GitHub Trending",
    "V2EX",
    "HuggingFace Papers",
    "Product Hunt",
    "OpenAI",
    "Anthropic",
    "GitHub Changelog",
    "Cloudflare Blog",
    "LangChain Blog",
    "Linux.do",
    "Reddit",
    "X/Twitter",
    "Follow Builders",
    "YouTube",
    "Bilibili",
    "Zhihu",
    "Xiaohongshu",
    "Google Trends",
    "AI Creator Opportunities",
    "Stack Overflow",
    "Medium AI",
    "DEV Community",
    "博客园",
)
ALWAYS_RELEVANT_FALLBACK_SOURCES = {
    "应用原文",
    *APPLICATION_FEEDS,
    "Google Workspace",
    "Microsoft 365",
    "OpenAI",
    "Anthropic",
    "GitHub Changelog",
    "Cloudflare Blog",
    "LangChain Blog",
    "Follow Builders",
    "HuggingFace Papers",
    "Google Trends",
    "AI Creator Opportunities",
}
AI_RELEVANCE_PATTERN = re.compile(
    r"(?i)(?:\bAI\b|\bLLM\b|\bMCP\b|\bRAG\b|agent|chatgpt|claude|"
    r"openai|anthropic|qwen|doubao|kimi|deepseek|neural|machine learning|"
    r"artificial intelligence|prompt|multimodal|diffusion|人工智能|大模型|"
    r"语言模型|智能体|多模态|提示词|生成式|机器学习|神经网络|豆包|千问)"
)
METRIC_PATTERN = re.compile(
    r"(?<![\d.])(?P<currency>US\$|USD\s*|\$)?"
    r"(?P<number>(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)\s*"
    r"(?P<scale>万|亿)?\s*(?P<unit>%|倍|美元|元)?", re.I,
)
ORDERED_ITEM_PATTERN = re.compile(
    r"(?ms)^\d+\.\s+.*?(?=^\d+\.\s+|^##\s+|\Z)"
)
CST = ZoneInfo("Asia/Shanghai")


def _metric_key(match):
    amount = Decimal(match["number"].replace(",", ""))
    amount *= {"万": 10000, "亿": 100000000}.get(match["scale"], 1)
    unit = "美元" if match["currency"] or match["unit"] == "美元" else match["unit"] or "数量"
    return amount, unit


class QualityMode(str, Enum):
    ORIGINAL = "original"
    REPAIRED = "repaired"
    FALLBACK = "fallback"


@dataclass(frozen=True)
class ValidationResult:
    valid: bool
    issues: tuple[str, ...]


@dataclass(frozen=True)
class QualityResult:
    content: str
    mode: QualityMode
    issues: tuple[str, ...]
    bindings: tuple[dict, ...] = ()


def filter_usable_items(
    items: Iterable[SourceItem],
    target_date: date,
    *,
    max_age_days: int | None = 45,
    require_exact_date: bool = False,
    require_published_at: bool = False,
) -> list[SourceItem]:
    usable = []
    earliest = (
        target_date - timedelta(days=max_age_days)
        if max_age_days is not None
        else None
    )
    latest = target_date
    for item in items:
        if not item.title.strip() or not _valid_http_url(item.url):
            continue
        published = _date_part(item.published_at if require_exact_date else item.metadata.get("freshness_at") or item.published_at)
        if require_published_at and _date_part(item.published_at) is None:
            continue
        if require_exact_date:
            if published != target_date:
                continue
        elif published and item.metadata.get("date_basis") not in {"deadline", "snapshot"}:
            if published > latest or (earliest is not None and published < earliest):
                continue
        usable.append(item)
    return usable


def application_evidence(item: SourceItem) -> bool:
    """Rankings, discussion and deadlines may inspire a question, not substantiate it."""
    return (bool(item.summary.strip())
            and item.source_tier != SourceTier.COMMUNITY
            and item.metadata.get("signal_type", "story") == "story"
            and item.metadata.get("date_basis") not in ("snapshot", "deadline", "rolling")
            and urlsplit(item.url).hostname not in ("github.com", "www.github.com"))


def validate_report(
    content: str,
    evidence: Iterable[SourceItem],
    *, application: bool = False,
) -> ValidationResult:
    items = list(evidence)
    issues = []
    if not re.search(r"^##\s+\d{2}\b", content, flags=re.MULTILINE):
        issues.append("report has no numbered sections")

    allowed = {_canonical_url(item.url): item for item in items}
    for url in _extract_urls(content):
        key = _canonical_url(url)
        if key not in allowed:
            issues.append(f"report URL is not in collected evidence: {url}")

    seen_item_urls = {}
    blocks = ORDERED_ITEM_PATTERN.findall(content)
    if application:
        sections = re.split(r"(?m)^##\s+\d{2}\s+", content)[1:]
        if (not 1 <= len(sections) <= 4 or len(sections) != len(blocks)
                or any(len(ORDERED_ITEM_PATTERN.findall(section)) != 1 for section in sections)):
            issues.append("应用观察每栏仅写一个编号条目，最多四栏")
    if not blocks:
        issues.append("report has no numbered items; use '1. **标题**' for each story")
    for index, block in enumerate(blocks, 1):
        block_urls = _extract_urls(block)
        if not block_urls:
            issues.append(f"numbered item {index} has no source URL")
        unique_block_urls = {
            _canonical_url(url): url
            for url in block_urls
        }
        for key, url in unique_block_urls.items():
            previous_index = seen_item_urls.get(key)
            if previous_index is not None:
                issues.append(
                    "report URL reused across numbered items "
                    f"{previous_index} and {index}: {url}"
                )
            else:
                seen_item_urls[key] = index

        block_items = [
            allowed[_canonical_url(url)]
            for url in block_urls
            if _canonical_url(url) in allowed
        ]
        if application:
            if not re.match(r"^\d+\.\s+\*\*[^*\n]+[？?]\*\*", block):
                issues.append(f"第 {index} 篇缺少加粗的问题标题")
            for field in ("判断", "行动", "说明"):
                if len(re.findall(r"(?m)^[ \t]*\*\*" + field + r"(?:\s*·\s*[^*\n]+)?\*\*\s*\S", block)) != 1:
                    issues.append(f"第 {index} 篇须有一段 **{field}**")
            cases = re.findall(r"(?m)^[ \t]*\*\*案例\s*·\s*[^*\n]+\*\*\s*\S", block)
            if not 1 <= len(cases) <= 2:
                issues.append(f"第 {index} 篇须有一至两个 **案例 · 组织或角色** 小标题")
            case_blocks = re.split(r"(?m)^[ \t]*\*\*案例\s*·", block)[1:]
            if any(not _extract_urls(re.split(r"(?m)^[ \t]*\*\*(?:行动|说明)", case)[0]) for case in case_blocks):
                issues.append(f"第 {index} 篇每个案例都须在行动前紧邻自己的来源")
            if not any(application_evidence(item) for item in block_items):
                issues.append(f"第 {index} 篇缺少应用证据，榜单、社区线索、活动或搜索热度不能独立成稿")
        if any(not item.summary.strip() for item in block_items):
            issues.append(f"numbered item {index} lacks usable source material; title-only writing is not allowed")
        # Facts must be supported by this item's citations, never another article.
        issues.extend(f"numbered item {index}: {issue}" for issue in _claim_issues(block, block_items))
        attributed = [item for item in block_items if item.metadata.get("requires_attribution")]
        missing_provider = any(item.source.casefold() not in block.casefold() for item in attributed)
        missing_marker = attributed and not any(marker in block for marker in ATTRIBUTION_MARKERS)
        if missing_provider or missing_marker:
            issues.append("secondary summary lacks explicit provider attribution")
        signal_types = {
            str(item.metadata.get("signal_type", "story"))
            for item in block_items
        }
        if "trend" in signal_types and not re.search(
            r"趋势|搜索|热度|关注|上升|下降|变化",
            block,
        ):
            issues.append(
                f"numbered item {index} treats a trend signal as a factual story"
            )
        if "opportunity" in signal_types and not re.search(
            r"报名|截止|招募|计划|活动|奖励|奖金|机会|申请",
            block,
        ):
            issues.append(
                f"numbered item {index} omits opportunity context"
            )

    for block in re.split(r"\n\s*\n", content):
        community_urls = [
            url
            for url in _extract_urls(block)
            if (
                _canonical_url(url) in allowed
                and allowed[_canonical_url(url)].source_tier
                == SourceTier.COMMUNITY
            )
        ]
        if community_urls and not any(
            marker in block for marker in ATTRIBUTION_MARKERS
        ):
            issues.append(
                "community-only claim lacks attribution: "
                + community_urls[0]
            )

    outside_items = ORDERED_ITEM_PATTERN.sub("", content)
    if any(line.strip() and not re.fullmatch(r"##\s+\d{2}\b.*|[-*_]{3,}", line.strip())
           for line in outside_items.splitlines()):
        issues.append("editorial text outside numbered items has no per-item evidence binding")
    issues.extend(_claim_issues(outside_items, items))

    return ValidationResult(not issues, tuple(issues))


def _claim_issues(content, items):
    issues = []
    evidence_text = "\n".join(
        f"{item.title}\n{item.summary}\n{item.engagement}"
        for item in items
    )
    for phrase in RESTRICTED_CLAIMS:
        if phrase in content and phrase not in evidence_text:
            issues.append(
                f"unsupported absolute or promotional claim: {phrase}"
            )
    evidence_metrics = {_metric_key(match) for match in METRIC_PATTERN.finditer(evidence_text)}
    for match in METRIC_PATTERN.finditer(content):
        if (match["currency"] or match["scale"] or match["unit"]) and _metric_key(match) not in evidence_metrics:
            issues.append(f"unsupported metric: {match[0].strip()}")
    active_sources = {item.source for item in items}
    active_sources.update(item.author for item in items if item.metadata.get("material_kind") == "application_notes")
    for source_name in KNOWN_SOURCE_NAMES:
        attributed = re.search(r"(?:据|援引|来源[:：]?)\s*" + re.escape(source_name), content)
        attributed = attributed or re.search(re.escape(source_name) + r"\s*(?:显示|表示|指出|称|披露)", content)
        if attributed and source_name not in active_sources:
            issues.append(
                f"report attributes a claim to unavailable source: {source_name}"
            )

    return issues


def _format_application(content: str) -> str:
    """Section typography is a layout concern, not a reason to reject sound reporting."""
    numbers = count(1)

    def heading(match):
        caption = match[1].strip().strip("*").strip()
        label, _, topic = caption.partition("·")
        if not re.fullmatch(r"[\u4e00-\u9fff]{4}", label.strip()):
            label, topic = "应用观察", caption
        subtitle = f" · {topic.strip()}" if topic.strip() else ""
        return f"## {next(numbers):02d} {label.strip()}{subtitle}"

    content = re.sub(r"(?m)^##[ \t]+\d{1,2}[ \t]+([^\n]+)$", heading, content)
    return re.sub(r"(?m)^[ \t]*(\*\*(?:判断|案例|行动|说明))", r"   \1", content)


def validate_repair_or_fallback(
    content: str,
    results: Mapping[str, SourceResult],
    *,
    target_date: date,
    repair: Callable[[str], str | None] | None,
    require_exact_date: bool = False,
    audit: Callable[[str], str | None] | None = None,
    history: list[dict] | None = None,
    application: bool = False,
) -> QualityResult:
    items = _usable_from_results(
        results,
        target_date,
        require_exact_date=require_exact_date,
    )
    def validate(candidate):
        return validate_report(candidate, items, application=application)

    if application:
        content = _format_application(content)
    initial = validate(content)
    final_issues = list(initial.issues)

    audit_attempted = False

    def accept(candidate, mode):
        nonlocal audit_attempted
        if audit is None:
            return QualityResult(candidate, mode, initial.issues)
        if audit_attempted:
            return None
        audit_attempted = True
        bindings, issues = review_evidence(candidate, items, audit, history or [],
                                          check_bound_claims=lambda block, bound: not _claim_issues(block, bound),
                                          target_date=target_date.isoformat())
        if not issues:
            return QualityResult(candidate, mode, initial.issues, bindings)
        final_issues.extend(issues)
        # The reviewer only returns bindings after checking the complete batch's IDs.
        # Keep exactly those unchanged blocks and re-check all cross-item constraints.
        if bindings:
            keep = {int(entry["id"]) for entry in bindings}
            numbers = iter(range(1, len(ORDERED_ITEM_PATTERN.findall(candidate)) + 1))
            kept = ORDERED_ITEM_PATTERN.sub(lambda match: match[0] if next(numbers) in keep else "", candidate)
            kept = _drop_empty_sections(kept)
            if validate(kept).valid:
                return QualityResult(kept, QualityMode.REPAIRED, tuple(final_issues), bindings)
        return None

    if initial.valid:
        accepted = accept(content, QualityMode.ORIGINAL)
        if accepted:
            return accepted

    if not initial.valid and repair is not None:
        repaired = repair(_repair_prompt(content, initial.issues, items, application=application))
        if repaired:
            if application:
                repaired = _format_application(repaired)
            repaired_validation = validate(repaired)
            if repaired_validation.valid:
                accepted = accept(repaired, QualityMode.REPAIRED)
                if accepted:
                    return accepted
            pruned = _prune_invalid_numbered_items(repaired, items, application=application)
            pruned_validation = validate(pruned)
            if pruned_validation.valid:
                accepted = accept(pruned, QualityMode.REPAIRED)
                if accepted:
                    return accepted
            final_issues.extend(
                f"repair: {issue}" for issue in repaired_validation.issues
            )

    if application and not audit_attempted and not initial.valid:
        pruned = _prune_invalid_numbered_items(content, items, application=True)
        if pruned and validate(pruned).valid:
            accepted = accept(pruned, QualityMode.REPAIRED)
            if accepted:
                return accepted

    fallback = build_signal_fallback(
        results,
        target_date=target_date,
        require_exact_date=require_exact_date,
    )
    return QualityResult(
        fallback,
        QualityMode.FALLBACK,
        tuple(final_issues),
    )


def build_signal_fallback(
    results: Mapping[str, SourceResult],
    *,
    target_date: date,
    require_exact_date: bool = False,
) -> str:
    parts = ["## 01 📡 今日来源速览", ""]
    for source, result in results.items():
        items = filter_usable_items(
            result.items,
            target_date,
            require_exact_date=require_exact_date,
            max_age_days=result.items[0].metadata.get("max_age_days", 45) if result.items else 45,
            require_published_at=result.items[0].metadata.get("require_published_at", False) if result.items else False,
        )
        if source not in ALWAYS_RELEVANT_FALLBACK_SOURCES:
            items = [item for item in items if _is_ai_relevant(item)]
        if not items:
            continue
        parts.append(f"### {source}")
        for item in items[:5]:
            signal_type = str(item.metadata.get("signal_type", "story"))
            if signal_type == "trend":
                lead = f"趋势信号：{item.title}"
            elif signal_type == "opportunity":
                lead = f"活动机会：{item.title}"
            elif item.source_tier == SourceTier.COMMUNITY:
                lead = f"据 {source} 社区：{item.title}"
            elif item.metadata.get("requires_attribution"):
                lead = f"据 {source} 整理：{item.title}"
            else:
                lead = item.title
            line = f"- **{lead}**"
            if item.summary:
                line += f"：{_compact(item.summary, 160)}"
            line += f" [来源]({item.url})"
            parts.append(line)
        parts.append("")
    if len(parts) == 2:
        parts.extend([
            "### 系统状态",
            "- 今日没有新增、可核实的 AI 动态。",
        ])
    return "\n".join(parts).strip()


def _usable_from_results(
    results: Mapping[str, SourceResult],
    target_date: date,
    *,
    require_exact_date: bool = False,
) -> list[SourceItem]:
    return [
        item
        for result in results.values()
        for item in filter_usable_items(
            result.items,
            target_date,
            require_exact_date=require_exact_date,
            max_age_days=result.items[0].metadata.get("max_age_days", 45) if result.items else 45,
            require_published_at=result.items[0].metadata.get("require_published_at", False) if result.items else False,
        )
    ]


def _repair_prompt(
    content: str,
    issues: Iterable[str],
    items: Iterable[SourceItem],
    *, application: bool = False,
) -> str:
    evidence_lines = [
        f"- [{item.source_tier.value}/{item.metadata.get('signal_type', 'story')}] {item.source}: "
        f"{item.title} | {item.url} | {item.summary}"
        for item in items
    ]
    return f"""修复下面的 AI 日报正文。只允许使用证据清单中的事实和 URL。

要求：
{"每栏限一个问题，格式为 ## 01 四字栏目 · 简短任务名。1. **问题** 后分段依次写导语、**判断**、**案例 · 角色** 小标题及有原文支持的操作和来源、**行动 · 动手试试**、**说明**。每段缩进三空格。每篇须有实际应用依据，不以榜单、讨论或活动单独成稿，无法举证的整篇删去。" if application else ""}
- 保留 `## NN` 编号栏目结构。
- 在事实和来源约束允许时保留面向读者的通俗解释、具体场景和可操作建议，不凭空补充效果或保证。
- 栏目副题控制在 12 个字内。保留做事的人、步骤、检查与限制。删掉无关的技术参数、产品缩写和模拟金额。案例和练习都用短句。
- 每条事件必须以 `1. **标题**` 这样的有序列表开头；所有正文都放入对应条目，不写条目外导语或总结。
- 社区来源必须明确写成“据社区讨论”或“有用户/开发者指出”。
- AIHOT 是二手摘要，必须明确写“据 AIHOT 整理”，不能改成官方原文或未经采集的原文 URL。
- 删除证据不支持的最快、第一、唯一、蓝海和确定性预测。
- 不得引用本次证据清单中不存在或抓取失败的数据源。
- 单一调查不得扩写成“所有请求”，不得把推测目的写成既定事实。
- 每个编号条目至少保留一个证据清单中的来源 URL。
- 同一来源 URL 只能保留在一个编号条目；合并互补信息并删除后续重复项，不保留空板块。
- 每个条目的主体、百分比、倍数、金额和限制必须来自该条自己引用的来源，禁止借用其他文章的数字。
- `trend` 证据只能写成趋势、搜索热度或后续观察，不能写成已发生的产品事实。
- `opportunity` 证据必须保留报名、截止、奖励、资格或行动信息，不能改写成普通新闻。
- 不得添加证据清单之外的 URL。
- 只输出修复后的 Markdown 正文。

检测到的问题：
{chr(10).join(f"- {issue}" for issue in issues)}

证据清单：
{chr(10).join(evidence_lines)}

待修复正文：
{content}
"""


def _prune_invalid_numbered_items(
    content: str,
    evidence: Iterable[SourceItem],
    *, application: bool = False,
) -> str:
    items = list(evidence)
    used_urls = set()

    def keep_valid(match: re.Match[str]) -> str:
        block = match.group(0).strip()
        candidate = f"## 01 应用校验\n\n{block}\n"
        urls = {_canonical_url(url) for url in _extract_urls(block)}
        if urls & used_urls or not validate_report(candidate, items, application=application).valid:
            return ""
        used_urls.update(urls)
        return match.group(0)

    return _drop_empty_sections(ORDERED_ITEM_PATTERN.sub(keep_valid, content))


def _drop_empty_sections(pruned: str) -> str:
    sections = re.split(r"(?m)(?=^##\s+)", pruned)
    kept = []
    for section in sections:
        if not section.strip():
            continue
        if section.lstrip().startswith("## ") and not ORDERED_ITEM_PATTERN.search(
            section
        ):
            continue
        kept.append(re.sub(r"^##\s+\d{2}\b", f"## {len(kept) + 1:02d}", section.strip()))
    return "\n\n".join(kept).strip()


def _extract_urls(content: str) -> list[str]:
    return [
        match.group(0).rstrip(".,;:，。；：")
        for match in URL_PATTERN.finditer(content)
    ]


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


def _date_part(value: str | None) -> date | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(CST)
        return parsed.date()
    except ValueError:
        return None


def _compact(value: str, limit: int) -> str:
    normalized = " ".join(value.split())
    if len(normalized) <= limit:
        return normalized
    return normalized[: limit - 1].rstrip() + "…"


def _is_ai_relevant(item: SourceItem) -> bool:
    return bool(AI_RELEVANCE_PATTERN.search(f"{item.title}\n{item.summary}"))
