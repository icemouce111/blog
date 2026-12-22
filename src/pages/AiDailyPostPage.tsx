import { Link, useParams } from 'react-router-dom'
import { AiDailyContent } from '@/components/ai-daily/AiDailyContent'
import { getAiDailyPost } from '@/lib/ai-daily'

export function AiDailyPostPage() {
  const { slug } = useParams<{ slug: string }>()
  const post = slug && getAiDailyPost(slug)
  if (!post) {
    return (
      <div className="site-container mx-auto py-16">
        <h1 className="site-serif text-3xl mb-6">这期日报不在档案中</h1>
        <Link to="/ai-daily">← 返回 AI 应用观察</Link>
      </div>
    )
  }
  return <AiDailyContent key={post.slug} post={post} />
}
