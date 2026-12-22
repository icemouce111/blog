import { useState } from 'react'
import { Link } from 'react-router-dom'
import type { AiDailyMeta } from '@/lib/ai-daily'

interface AiDailyArchiveListProps {
  archive: AiDailyMeta[]
}

export function AiDailyArchiveList({ archive }: AiDailyArchiveListProps) {
  const [expanded, setExpanded] = useState(false)
  if (archive.length === 0) return null

  const visibleArchive = expanded ? archive : archive.slice(0, 8)

  return (
    <section className="ai-daily-archive" aria-labelledby="daily-archive-heading">
      <div className="ai-daily-section-label">
        <h2 id="daily-archive-heading">往期简报</h2>
        <span>{archive.length} 期</span>
      </div>
      <ol className="ai-daily-archive-list">
        {visibleArchive.map((post) => (
          <li key={post.slug}>
            <Link to={`/ai-daily/${post.slug}`}>
              <time dateTime={post.dateISO} title={post.date}>{post.dateISO.slice(5).replace('-', '.')}</time>
              <span className="ai-daily-archive-copy">
                <span className="ai-daily-archive-title ai-daily-serif">{post.leadTitle}</span>
                <span className="ai-daily-archive-note">
                  {post.isSignalArchive ? '来源速览 · ' + post.sourceCount + ' 个链接' : post.isApplication ? post.storyCount + ' 篇应用观察' : '往期日报'}
                </span>
              </span>
              <span className="ai-daily-archive-arrow" aria-hidden="true">
                ↗
              </span>
            </Link>
          </li>
        ))}
      </ol>
      {archive.length > 8 && (
        <button
          aria-expanded={expanded}
          className="ai-daily-archive-toggle"
          onClick={() => setExpanded((current) => !current)}
          type="button"
        >
          {expanded ? '收起往期' : `查看全部 ${archive.length} 期`}
        </button>
      )}
    </section>
  )
}
