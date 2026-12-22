import {
  createIssueId,
  createIssueNavigation,
  isAiDailySlug,
  parseAiDailyContent,
  parseFrontmatter,
  sourceGroups,
  type ParsedAiDailyContent,
} from './ai-daily-parser'

export interface AiDailyMeta {
  slug: string
  title: string
  date: string
  dateISO: string
  description: string
  issueId: string
  leadTitle: string
  leadSummary: string
  storyCount: number
  sourceCount: number
  readingMinutes: number
  isSignalArchive: boolean
  isApplication: boolean
}

export interface AiDailyPost extends AiDailyMeta {
  content: string
  parsed: ParsedAiDailyContent
  newerSlug: string | null
  olderSlug: string | null
}

interface AiDailyRecord extends AiDailyMeta {
  content: string
  parsed: ParsedAiDailyContent
}

const markdownModules = import.meta.glob('../content/ai-daily/*.md', {
  query: '?raw',
  import: 'default',
  eager: true,
})

function formatDate(dateISO: string) {
  if (!dateISO) return ''
  return new Intl.DateTimeFormat('zh-CN', {
    year: 'numeric',
    month: 'long',
    day: 'numeric',
    timeZone: 'Asia/Shanghai',
  }).format(new Date(`${dateISO}T00:00:00+08:00`))
}

function createRecord(filePath: string, raw: string): AiDailyRecord | null {
  const slug = filePath.replace('../content/ai-daily/', '').replace(/\.md$/, '')
  if (!isAiDailySlug(slug)) return null

  const { data, content } = parseFrontmatter(raw)
  const dateISO = (data.date as string) || slug
  const parsed = parseAiDailyContent(content, data.format === 'application')
  const first = parsed.chapters[0]
  const groups = parsed.isSignalArchive ? sourceGroups(parsed.sections[0].markdown) : []
  const archiveLeadTitle = groups.length === 1 && groups[0].source === '系统状态'
    ? '当日暂无新增可核实的动态'
    : groups.slice(0, 3).map(group => group.source).join('、') + (groups.length > 3 ? ' 等 ' + groups.length + ' 个来源' : ' 来源速览')
  const archiveLeadSummary = '这期保留了公开来源，尚未形成新的应用判断。'

  return {
    slug,
    title: (data.title as string) || `AI 行动情报站 - ${dateISO}`,
    date: formatDate(dateISO),
    dateISO,
    description: (data.description as string) || '',
    issueId: createIssueId(dateISO),
    leadTitle: parsed.isSignalArchive
      ? archiveLeadTitle
      : first?.title || parsed.leadStory?.title || (data.title as string) || slug,
    leadSummary: parsed.isSignalArchive
      ? archiveLeadSummary
      : first?.blocks[0]?.body || parsed.leadStory?.summaryMarkdown || (data.description as string) || '',
    storyCount: parsed.chapters.length || parsed.storyCount,
    sourceCount: parsed.sourceCount,
    readingMinutes: parsed.readingMinutes,
    isSignalArchive: parsed.isSignalArchive,
    isApplication: Boolean(first),
    content,
    parsed,
  }
}

const records = Object.entries(markdownModules)
  .map(([filePath, raw]) => createRecord(filePath, raw as string))
  .filter((record): record is AiDailyRecord => record !== null)
  .toSorted((a, b) => b.dateISO.localeCompare(a.dateISO))

function toMeta(record: AiDailyRecord): AiDailyMeta {
  return {
    slug: record.slug,
    title: record.title,
    date: record.date,
    dateISO: record.dateISO,
    description: record.description,
    issueId: record.issueId,
    leadTitle: record.leadTitle,
    leadSummary: record.leadSummary,
    storyCount: record.storyCount,
    sourceCount: record.sourceCount,
    readingMinutes: record.readingMinutes,
    isSignalArchive: record.isSignalArchive,
    isApplication: record.isApplication,
  }
}

export function getAiDailyPosts(): AiDailyMeta[] {
  return records.map(toMeta)
}

export function getLatestBriefing(): AiDailyPost | null {
  const issue = records.find((post) => post.isApplication) ?? records[0]
  return issue ? getAiDailyPost(issue.slug) : null
}

export function getAiDailyPost(slug: string): AiDailyPost | null {
  const record = records.find((item) => item.slug === slug)
  if (!record) return null

  const navigation = createIssueNavigation(
    records.map((item) => item.slug),
    slug
  )

  return {
    ...toMeta(record),
    content: record.content,
    parsed: record.parsed,
    newerSlug: navigation.newer,
    olderSlug: navigation.older,
  }
}
