import { useEffect } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { Disclosure } from '@/components/ui/disclosure'
import { MarkdownContent } from '@/components/reading/MarkdownContent'
import { getAiDailyPosts, type AiDailyPost } from '@/lib/ai-daily'
import { sourceGroups } from '@/lib/ai-daily-parser'
import { getGithubDailyPost } from '@/lib/github-daily'
import { getOpportunityGroups } from '@/lib/ai-opportunities'
import { AiDailyMasthead } from './AiDailyMasthead'
import { AiDailyArchiveList } from './AiDailyIssueList'
import { AiTrendInsights, hasTrends } from './AiTrendInsights'
import { AiOpportunityRadar } from './AiOpportunityRadar'
import { BriefingNav } from './BriefingNav'
import { BriefingStory } from './BriefingStory'
import { Copy } from './BriefingFigures'
import './ai-daily.css'
import './ai-briefing.css'

function SourceList({ markdown }: { markdown: string }) {
  const groups = sourceGroups(markdown)
  return (
    <div className="source-list">
      {groups.map(({ source, count, body }) => (
        body ? <Disclosure key={source}>
          <summary>{source}{count > 0 && <span>{count} 条</span>}</summary>
          <Copy>{body}</Copy>
        </Disclosure> : <Copy key={source}>{source}</Copy>
      ))}
    </div>
  )
}

function LegacyIssue({ post }: { post: AiDailyPost }) {
  const { parsed } = post
  return (
    <article className="edition legacy" id="legacy-issue">
      <h1>{post.leadTitle}</h1>
      {post.isSignalArchive ? (
        <p className="annotation">{post.leadSummary}</p>
      ) : (
        <>
          {parsed.leadStory?.bodyMarkdown && <Copy>{parsed.leadStory.bodyMarkdown}</Copy>}
          {parsed.sections.filter(section => section.markdown).map(section => (
            <section id={section.id} key={section.id}>
              <h2>{section.title}</h2>
              <MarkdownContent sections={[]}>{section.markdown}</MarkdownContent>
            </section>
          ))}
          {parsed.fallbackMarkdown && <MarkdownContent sections={[]}>{parsed.fallbackMarkdown}</MarkdownContent>}
        </>
      )}
    </article>
  )
}

function useIssueAnchor() {
  const { hash, pathname } = useLocation()
  useEffect(() => {
    function follow() {
      let id = window.location.hash.slice(1)
      if (!id) return
      try { id = decodeURIComponent(id) } catch { return }
      const target = document.getElementById(id)
      if (!target) return
      const details = target.closest('details')
      if (details) details.open = true
      target.scrollIntoView({ block: 'start' })
    }
    follow()
    window.addEventListener('hashchange', follow)
    return () => window.removeEventListener('hashchange', follow)
  }, [hash, pathname])
}

export function AiDailyContent({ post, index = false }: { post: AiDailyPost; index?: boolean }) {
  useIssueAnchor()
  useEffect(() => {
    const previous = document.title
    document.title = (post.isSignalArchive ? '来源速览' : post.leadTitle) + ' · ' + post.dateISO + ' | AI 应用观察'
    return () => { document.title = previous }
  }, [post])
  const posts = getAiDailyPosts()
  const latest = posts[0]
  const { chapters, sections } = post.parsed
  const sourceSection = sections.find(section => /来源速览|原始信号归档/.test(section.title))
  const sourceCount = sourceSection?.markdown.match(/^\s*(?:[-*+]|\d+\.)\s+.*https?:/gm)?.length ?? 0
  const current = latest.slug === post.slug
  const opportunities = getOpportunityGroups()
  const github = index ? null : getGithubDailyPost(post.slug)
  const showTrends = index && hasTrends
  const topics = chapters.map((item, i) => ({
    id: item.id, label: item.label, title: item.title, number: String(i + 1).padStart(2, '0'),
  }))
  const links = [
    ...topics,
    ...(!chapters.length ? [{ id: 'legacy-issue', label: '本期简报', title: post.leadTitle }] : []),
    ...(!chapters.length && !post.isSignalArchive
      ? sections.filter(section => section.markdown).map(section => ({
          id: section.id, number: section.number, label: '往期栏目', shortcut: '栏目 ' + section.number, title: section.title,
        }))
      : []),
    ...(showTrends ? [{ id: 'trend-heading', label: '趋势回看', title: '近周、近月和更长时间的应用变化' }] : []),
    ...(post.isSignalArchive ? [{ id: 'sources', label: '来源速览', title: '按来源展开本期材料' }] : []),
    { id: 'more', label: '资料与往期', title: '原始资料、独立开源榜与创作者机会' },
  ]
  return (
    <div className="briefing">
      <link rel="alternate" type="application/rss+xml" title="AI 应用观察" href="/ai-daily.xml" />
      <div className="wrap">
        <AiDailyMasthead post={post} posts={posts} index={index} />
        {index && !current && (
          <p className="freshness">
            <Link to={'/ai-daily/' + latest.slug}>{latest.date} 更新了来源速览 ↗</Link>
            <span>以下是 {post.date} 的应用观察</span>
          </p>
        )}
        <BriefingNav links={links} />
        <div className="issue-body" id="latest-issue-heading">
          {chapters.map((chapter, i) => (
            <BriefingStory chapter={chapter} number={topics[i].number} key={chapter.id} />
          ))}
          {!chapters.length && <LegacyIssue post={post} />}
          {post.isSignalArchive && sourceSection && (
            <section id="sources" className="source-section">
              <h2 id={sourceSection.id}>原始资料{sourceCount ? ' · ' + sourceCount + ' 条' : ''}</h2>
              <SourceList markdown={sourceSection.markdown} />
            </section>
          )}
          {showTrends && <AiTrendInsights />}
        </div>
        <footer className="footer" id="more">
          <h2 className="eyebrow"><span className="serial">↓</span>资料与往期</h2>
          <div className="tail">
            {sourceSection && !post.isSignalArchive && <a href="#sources">当期来源速览{sourceCount ? ' · ' + sourceCount + ' 条' : ''}</a>}
            <Link id="github-picks" to={github ? '/github/' + github.slug : '/github'}>独立开源榜 ↗</Link>
            {index || current ? <a href="#creator-opportunities">创作者机会 ↓</a> : <Link to="/ai-daily#creator-opportunities">最新创作者机会 ↗</Link>}
            <a href="/ai-daily.xml">订阅 RSS ↗</a>
            <a href="#briefing-top">回到开头 ↑</a>
          </div>
          {post.parsed.footer && <p className="note">{post.parsed.footer.replace(/^\*|\*$/g, '')}</p>}
          {sourceSection && post.isApplication && (
            <Disclosure id="sources" className="resource">
              <summary id={sourceSection.id}>本期原始资料{sourceCount ? ' · ' + sourceCount + ' 条' : ''}</summary>
              <SourceList markdown={sourceSection.markdown} />
            </Disclosure>
          )}
          {(index || current) && (
            <Disclosure id="creator-opportunities" className="resource">
              <summary>创作者机会 · {opportunities.recommended.length} 项可尝试，{opportunities.pending.length} 条待核实</summary>
              <AiOpportunityRadar id="radar" variant="issue" number="" />
            </Disclosure>
          )}
          <nav className="adjacent" aria-label="相邻日报">
            {post.newerSlug && <Link to={'/ai-daily/' + post.newerSlug}>← 更新一期 · {post.newerSlug}</Link>}
            {post.olderSlug && <Link to={'/ai-daily/' + post.olderSlug}>更早一期 · {post.olderSlug} →</Link>}
          </nav>
          <AiDailyArchiveList archive={posts.filter(item => item.slug !== post.slug)} />
        </footer>
      </div>
    </div>
  )
}
