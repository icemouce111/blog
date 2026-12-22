import { Link, useNavigate } from 'react-router-dom'
import type { AiDailyMeta } from '@/lib/ai-daily'

export function AiDailyMasthead({ post, posts, index }: {
  post: AiDailyMeta
  posts: AiDailyMeta[]
  index: boolean
}) {
  const navigate = useNavigate()
  return (
    <header className="top" id="briefing-top">
      <Link to="/ai-daily" className="brand" aria-label="AI 应用观察首页">
        <span className="studio-brand-mark" aria-hidden="true">im<span>↗</span></span>
        AI 应用观察
      </Link>
      <div className="issue">
        {index ? <Link to={'/ai-daily/' + post.slug}>本期链接 ↗</Link> : <Link to="/ai-daily">← 情报首页</Link>}
        <select aria-label="按日期阅读" value={post.slug} onChange={event => navigate('/ai-daily/' + event.target.value)}>
          {posts.map(issue => (
            <option key={issue.slug} value={issue.slug}>{issue.dateISO.replaceAll('-', '.')}</option>
          ))}
        </select>
      </div>
    </header>
  )
}
