import { AiDailyContent } from '@/components/ai-daily/AiDailyContent'
import { getLatestBriefing } from '@/lib/ai-daily'

export function AiDailyPage() {
  const post = getLatestBriefing()
  if (!post) return <h1 className="site-container mx-auto py-16">第一期 AI 应用观察正在准备中</h1>
  return <AiDailyContent key={post.slug} post={post} index />
}
