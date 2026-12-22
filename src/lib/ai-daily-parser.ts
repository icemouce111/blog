export interface AiDailySection {
  number: string
  title: string
  id: string
  markdown: string
}

export interface AiDailyLeadStory {
  title: string
  summaryMarkdown: string
  bodyMarkdown: string
  confidence: string
  sourceUrl: string
}

export interface ParsedAiDailyContent {
  sections: AiDailySection[]
  chapters: BriefingChapter[]
  leadStory: AiDailyLeadStory | null
  storyCount: number
  sourceCount: number
  readingMinutes: number
  isSignalArchive: boolean
  footer: string
  fallbackMarkdown: string
}

interface FirstStoryItem {
  raw: string
  remainingMarkdown: string
}

const listItemPattern = /^\s{0,3}(?:(?:\d+\.|[-*+])\s+|\*\*\d+\.\s*)/
const standaloneStoryTitlePattern = /^\s{0,3}\*\*(?!\[)[^*\n]+\*\*\s*$/
const urlPattern = /https?:\/\/[^\s)>\]]+/g

function isStoryStart(line: string) {
  return listItemPattern.test(line) || standaloneStoryTitlePattern.test(line)
}

function unquoteYamlScalar(value: string) {
  const trimmed = value.trim()
  if (
    (trimmed.startsWith('"') && trimmed.endsWith('"')) ||
    (trimmed.startsWith("'") && trimmed.endsWith("'"))
  ) {
    return trimmed.slice(1, -1)
  }
  return trimmed
}

export function parseFrontmatter(raw: string): {
  data: Record<string, unknown>
  content: string
} {
  const match = raw.match(/^---\r?\n([\s\S]*?)\r?\n---\r?\n?/)
  if (!match) return { data: {}, content: raw }

  const data: Record<string, unknown> = {}
  let arrayKey = ''
  let arrayValue: string[] = []

  for (const line of match[1].split('\n')) {
    const listMatch = line.match(/^\s+-\s+(.+)/)
    if (listMatch && arrayKey) {
      arrayValue.push(unquoteYamlScalar(listMatch[1]))
      continue
    }

    if (arrayKey) {
      data[arrayKey] = arrayValue
      arrayKey = ''
      arrayValue = []
    }

    const keyValue = line.match(/^(\w[\w-]*)\s*:\s*(.*)$/)
    if (!keyValue) continue
    const value = keyValue[2].trim()
    if (value) {
      data[keyValue[1]] = unquoteYamlScalar(value)
    } else {
      arrayKey = keyValue[1]
    }
  }

  if (arrayKey) {
    data[arrayKey] = arrayValue
  }

  return { data, content: raw.slice(match[0].length) }
}

export function isAiDailySlug(slug: string) {
  return /^\d{4}-\d{2}-\d{2}$/.test(slug)
}

export function createIssueId(dateISO: string) {
  return dateISO.replaceAll('-', '')
}

export function createIssueNavigation(sortedSlugs: string[], currentSlug: string) {
  const index = sortedSlugs.indexOf(currentSlug)
  return {
    newer: index > 0 ? sortedSlugs[index - 1] : null,
    older: index >= 0 && index < sortedSlugs.length - 1 ? sortedSlugs[index + 1] : null,
  }
}

function createSectionId(number: string, title: string) {
  return `${number}-${title}`
    .toLowerCase()
    .replace(/\s+/g, '-')
    .replace(/[^\w\u4e00-\u9fff-]/g, '')
}

function cleanSectionTitle(title: string) {
  return title.replace(/^[^\p{L}\p{N}]+/u, '').trim()
}

function extractFirstStoryItem(markdown: string): FirstStoryItem | null {
  const lines = markdown.split('\n')
  const start = lines.findIndex(isStoryStart)
  if (start < 0) return null

  let end = start + 1
  while (end < lines.length) {
    const line = lines[end]
    if (isStoryStart(line) || /^#{2,3}\s+/.test(line) || /^---\s*$/.test(line)) {
      break
    }
    end += 1
  }

  return {
    raw: lines.slice(start, end).join('\n').trim(),
    remainingMarkdown: [...lines.slice(0, start), ...lines.slice(end)].join('\n').trim(),
  }
}

function parseLeadStory(raw: string): AiDailyLeadStory {
  const firstLine = raw.split('\n')[0].replace(listItemPattern, '').trim()
  const title = (
    raw.match(/\*\*(.+?)\*\*/)?.[1]?.trim() || firstLine
  ).replace(/^\d+\.\s*/, '')
  const confidenceMatch = raw.match(/\*\*\[([^\]]+)\]\*\*|\[([^\]]*置信度|单源信号)\]/)
  const confidence = confidenceMatch?.[1] || confidenceMatch?.[2] || ''
  const sourceUrl = raw.match(urlPattern)?.[0] || ''
  const summaryMarkdown = raw
    .replace(listItemPattern, '')
    .replace(/\*\*(.+?)\*\*/, '')
    .replace(/\*\*\[[^\]]+\]\*\*|\[[^\]]*(?:置信度|单源信号)\]/g, '')
    .replace(/\[链接\]\(https?:\/\/[^)]+\)/g, '')
    .replace(urlPattern, '')
    .replace(/\n{3,}/g, '\n\n')
    .trim()

  const bodyMarkdown = raw
    .replace(listItemPattern, '')
    .replace(/\*\*(.+?)\*\*/, '')
    .replace(/^\s+(?=https?:\/\/)/gm, '')
    .trim()
  return { title, summaryMarkdown, bodyMarkdown, confidence, sourceUrl }
}

export function sourceGroups(markdown: string) {
  // Keep old project lists accessible after the sources about real use.
  const priority = ['应用原文', 'Google Workspace', 'Microsoft 365', 'Salesforce', 'OpenAI', 'Anthropic', 'AIHOT']
  return markdown.split(/^###\s+/m).filter(group => group.trim()).map(group => {
    const [source, ...lines] = group.trim().split('\n')
    const count = lines.filter(line => /^\s*(?:[-*+]|\d+\.)\s/.test(line)).length
    const order = priority.indexOf(source)
    const rank = order >= 0 ? order : source === 'GitHub Trending' ? priority.length + 1 : priority.length
    return { source, count, body: lines.join('\n').trim(), rank }
  }).toSorted((a, b) => a.rank - b.rank)
}

function extractSections(content: string) {
  const numberedHeadings = [...content.matchAll(/^##\s+(\d{2})\s+(.+)$/gm)]

  return numberedHeadings.map((match) => {
    const bodyStart = (match.index ?? 0) + match[0].length
    const nextHeading = content.slice(bodyStart).search(/\n##\s+/)
    const bodyEnd = nextHeading >= 0 ? bodyStart + nextHeading : content.length
    const title = cleanSectionTitle(match[2])

    return {
      number: match[1],
      title,
      id: createSectionId(match[1], title),
      markdown: content
        .slice(bodyStart, bodyEnd)
        .trim()
        .replace(/\n---\s*$/, '')
        .trim(),
    }
  })
}

export interface BriefingBlock {
  kind: string
  label: string
  body: string
}

export interface BriefingChapter {
  id: string
  label: string
  topic: string
  title: string
  blocks: BriefingBlock[]
}

// A numbered story stays readable as Markdown and is audited as one unit.
// Bold text inside a paragraph isn't a field, only the named line prefixes are.
function parseChapter(section: AiDailySection): BriefingChapter[] {
  const [label, ...topic] = section.title.split(/\s*·\s*/)
  const stories = section.markdown.split(/(?=^\d+\.\s+\*\*)/m).filter(Boolean)
  return stories.flatMap((story, index) => {
    const heading = story.match(/^\d+\.\s+\*\*([^*\n]+)\*\*/)
    if (!heading) return []
    const body = story.slice(heading[0].length).replace(/^ {1,4}/gm, '').trim()
    const fields = [...body.matchAll(/^\*\*(线索|判断|案例|说明|行动|补读|图表|读数|数字|表格|指令|练习|答案)(?:\s*·\s*([^*\n]+))?\*\*[ \t]*/gm)]
    const blocks = [{ kind: '导语', label: '', body: body.slice(0, fields[0]?.index).trim() }]
    fields.forEach((field, i) => {
      blocks.push({
        kind: field[1],
        label: field[2]?.trim() || '',
        body: body.slice(field.index + field[0].length, fields[i + 1]?.index).trim(),
      })
    })
    const title = heading[1].trim()
    const subject = topic.join(' · ')
    return [{
      id: 'story-' + section.number + (index ? '-' + (index + 1) : ''),
      label,
      topic: subject.replace(/[？?]$/, '') === title.replace(/[？?]$/, '') ? '' : subject,
      title,
      blocks,
    }]
  })
}

export function parseAiDailyContent(content: string, application = false): ParsedAiDailyContent {
  const footer = content.match(/^\*本(?:日报|情报)[\s\S]*?\*$/m)?.[0] || ''
  const editorialContent = footer
    ? content
        .slice(0, content.indexOf(footer))
        .replace(/\n---\s*$/, '')
        .trimEnd()
    : content
  const sections = extractSections(editorialContent)
  const originalSectionMarkdown = sections.map((section) => section.markdown)
  const isSignalArchive = Boolean(
    sections[0]?.title.includes('原始信号归档')
    || sections[0]?.title.includes('今日来源速览'),
  )
  const chapters = application ? sections.flatMap(parseChapter) : []
  const firstItem = sections[0] && !isSignalArchive && !chapters.length
    ? extractFirstStoryItem(sections[0].markdown)
    : null
  const leadStory = firstItem ? parseLeadStory(firstItem.raw) : null

  if (sections[0] && firstItem) {
    sections[0] = { ...sections[0], markdown: firstItem.remainingMarkdown }
  }

  const urls = (editorialContent.match(urlPattern) || []).map((url) =>
    url.replace(/[.,;:]+$/, '')
  )
  const storyCount = originalSectionMarkdown.reduce(
    (total, markdown) =>
      total + markdown.split('\n').filter(isStoryStart).length,
    0
  )
  const readableContent = editorialContent.replace(/[#>*_`|:[\]()!-]/g, ' ')
  const readableUnits =
    (readableContent.match(/[\u4e00-\u9fff]/g)?.length || 0) +
    (readableContent.match(/[A-Za-z0-9]+/g)?.length || 0)
  return {
    sections,
    chapters,
    leadStory,
    storyCount,
    sourceCount: new Set(urls).size,
    readingMinutes: Math.max(1, Math.ceil(readableUnits / 500)),
    isSignalArchive,
    footer,
    fallbackMarkdown: sections.length ? '' : editorialContent.trim(),
  }
}
