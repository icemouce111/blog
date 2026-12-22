import { useState, type ReactNode } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { Disclosure } from '@/components/ui/disclosure'
import type { BriefingBlock } from '@/lib/ai-daily-parser'

export function Copy({ children }: { children: string }) {
  return (
    <ReactMarkdown
      remarkPlugins={[remarkGfm]}
      disallowedElements={['img']}
      components={{
        a: ({ href, children }) => (
          <a href={href} {...(href?.startsWith('http') ? { target: '_blank', rel: 'noopener noreferrer' } : {})}>
            {children}
          </a>
        ),
      }}
    >
      {children}
    </ReactMarkdown>
  )
}

export function More({ block, className }: { block?: BriefingBlock; className?: string }) {
  if (!block) return null
  return (
    <Disclosure className={className}>
      <summary>{block.label || block.kind}</summary>
      <Copy>{block.body}</Copy>
    </Disclosure>
  )
}

// The plain Markdown table remains useful in RSS and when the visual cannot be drawn.
function dataTable(body: string) {
  const [caption, table = '', ...notes] = body.split(/\n\s*\n/)
  const [columns = [], , ...rows] = table.split('\n').map(line =>
    line.split('|').slice(1, -1).map(value => value.trim()),
  )
  return { caption, columns, rows, notes }
}

function Panel({ block, control, children }: {
  block: BriefingBlock
  control?: ReactNode
  children: ReactNode
}) {
  return (
    <figure className="panel" aria-label={block.label}>
      <div className="panelTitle"><b>{block.label}</b>{control}</div>
      <p className="micro">{block.body.split('\n')[0]}</p>
      {children}
    </figure>
  )
}

export function SeriesChart({ block, method }: { block: BriefingBlock; method?: BriefingBlock }) {
  const [choice, setChoice] = useState(0)
  const { columns, rows, notes } = dataTable(block.body)
  const months = columns.slice(1, -2)
  const row = rows[choice]
  const max = Number(row?.at(-2))
  const values = row?.slice(1, -2)
  if (!row || !months.length || values.length !== months.length || !(max > 0)
    || values.some(value => !Number.isFinite(Number(value)) || Number(value) < 0 || Number(value) > max)) {
    return <><Copy>{block.body}</Copy><More block={method} /></>
  }
  return (
    <Panel block={block} control={
      <select aria-label="切换产出类型" value={choice} onChange={event => setChoice(Number(event.target.value))}>
        {rows.map(([name], index) => <option value={index} key={name}>{name}</option>)}
      </select>
    }>
      <div className="bars" role="group" aria-label={row[0] + ' · ' + columns[0]}>
        {months.map((month, index) => (
          <div className="bar" key={month}>
            <div className="ink">
              <b>{values[index]}</b>
              <i style={{ height: (Number(values[index]) / max * 77) + '%' }} />
            </div>
            <small>{month}</small>
          </div>
        ))}
      </div>
      <figcaption aria-live="polite">{row.at(-1)}</figcaption>
      <More block={method} className="method" />
      <div className="micro"><Copy>{notes.join('\n\n')}</Copy></div>
    </Panel>
  )
}

export function PracticeTable({ block }: { block: BriefingBlock }) {
  const [keep, setKeep] = useState(true)
  const { columns, rows, notes } = dataTable(block.body)
  if (columns.length !== 3 || rows.some(row => row.length !== 3) || !rows.length || notes.length !== 2) {
    return <Copy>{block.body}</Copy>
  }
  return (
    <Panel block={block}>
      <div className="controls" role="group" aria-label="选择整理方法">
        <button type="button" aria-pressed={!keep} onClick={() => setKeep(false)}>覆盖原话</button>
        <button type="button" aria-pressed={keep} onClick={() => setKeep(true)}>另加一列</button>
      </div>
      <table className={keep ? '' : 'overwritten'} aria-label={block.label}>
        <thead><tr>
          <th scope="col">{columns[0]}</th>
          <th scope="col">{columns[1]}{!keep && '（已覆盖）'}</th>
          {keep && <th scope="col">{columns[2]}</th>}
        </tr></thead>
        <tbody>
          {rows.map(([id, original, category]) => (
            <tr key={id}>
              <td>{id}</td>
              <td>{keep ? original : category}</td>
              {keep && <td>{category}</td>}
            </tr>
          ))}
        </tbody>
      </table>
      <figcaption className="result" aria-live="polite">{notes[keep ? 0 : 1]}</figcaption>
    </Panel>
  )
}
