import type { BriefingBlock, BriefingChapter } from '@/lib/ai-daily-parser'
import { Phrase } from './BriefingNav'
import { Copy, More, PracticeTable, SeriesChart } from './BriefingFigures'

function Case({ block, lead, panel = false }: { block: BriefingBlock; lead: boolean; panel?: boolean }) {
  const [heading, ...lines] = block.body.split('\n')
  const paragraphs = lines.join('\n').trim().split(/\n\s*\n/)
  const refs = paragraphs.at(-1)?.startsWith('[') ? paragraphs.pop() : undefined
  const Heading = lead ? 'h2' : 'h3'
  return (
    <article className={panel ? 'case panel' : 'case'}>
      <p className="micro">{block.label}</p>
      <Heading>{heading.replace(/^（(.+)）$/, '$1')}</Heading>
      <Copy>{paragraphs.join('\n\n')}</Copy>
      {refs && <div className="refs"><Copy>{refs}</Copy></div>}
    </article>
  )
}

export function BriefingStory({ chapter, number }: { chapter: BriefingChapter; number: string }) {
  const { blocks, id, label, title, topic } = chapter
  const field = (kind: string) => blocks.find(block => block.kind === kind)
  const cases = blocks.filter(block => block.kind === '案例')
  const chart = field('图表')
  const table = field('表格')
  const figures = field('数字')
  const exercise = field('练习')
  const take = field('判断')
  const action = field('行动')
  const intro = field('导语')?.body
  const note = field('说明')
  const lead = number === '01'
  const beside = !chart && !table && !figures && cases.length === 1 && Boolean(take || intro)
  const hero = chart || (lead && beside)
  const Heading = lead ? 'h1' : 'h2'
  const heading = <Heading id={id + '-title'}><Phrase title={title} /></Heading>
  const text = (
    <>
      {intro && <Copy>{intro}</Copy>}
      {take && <div className="take"><b>我的判断</b><Copy>{take.body}</Copy></div>}
      <More block={field('指令')} className="prompt" />
    </>
  )

  return (
    <section className="edition" id={id} aria-labelledby={id + '-title'}>
      <div className="secHead">
        <p className="eyebrow">
          <span className="serial">{number}</span>{label}
          {topic && <span className="topic">{topic}</span>}
        </p>
        {field('线索') && <span className="micro">{field('线索')?.body}</span>}
      </div>
      {!hero && heading}
      {chart || table || beside ? (
        <div className={hero ? 'hero' : 'spread'}>
          <div className={hero ? 'leader' : undefined}>{hero && heading}{text}</div>
          {chart && <SeriesChart block={chart} method={field('读数')} />}
          {table && <PracticeTable block={table} />}
          {beside && <Case block={cases[0]} lead={lead} panel />}
        </div>
      ) : (intro || take) && <div className="dek">{text}</div>}
      {figures && (
        <div className="marketFigures">
          {figures.body.split('\n').map(line => {
            const [value, description] = line.split('|')
            return <p key={line}><strong>{value}</strong>{description}</p>
          })}
        </div>
      )}
      {!beside && cases.length > 0 && (
        <div className="cases">
          {cases.map((item, i) => <Case key={i} lead={lead} block={item} />)}
        </div>
      )}
      {action && (
        <aside className="action"><strong>{action.label || '动手试试'}</strong><div><Copy>{action.body}</Copy></div></aside>
      )}
      {note && <div className="annotation"><Copy>{note.body}</Copy></div>}
      <More block={field('补读')} className="follow" />
      {exercise && (
        <div className="training">
          <p className="micro">{exercise.label || '练习'}</p>
          <blockquote>{exercise.body}</blockquote>
          <More block={field('答案')} />
        </div>
      )}
    </section>
  )
}
