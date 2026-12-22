import { useEffect, useRef, useState } from 'react'
import { List } from 'lucide-react'
import { Disclosure } from '@/components/ui/disclosure'

interface Destination {
  id: string
  label: string
  title: string
  number?: string
  shortcut?: string
}

export function Phrase({ title }: { title: string }) {
  const comma = title.indexOf('，')
  if (comma < 0) return title
  return <>{title.slice(0, comma + 1)}<span className="phrase">{title.slice(comma + 1)}</span></>
}

export function BriefingNav({ links }: { links: Destination[] }) {
  const nav = useRef<HTMLElement>(null)
  const [active, setActive] = useState(links[0]?.id)

  useEffect(() => {
    const bar = nav.current
    const menu = bar?.querySelector('details')
    if (!bar || !menu) return
    const sections = links.map(link => document.getElementById(link.id))
    const update = () => {
      const bottom = bar.getBoundingClientRect().bottom
      if (menu.open) menu.style.setProperty('--menu-top', bottom + 'px')
      const current = sections.findLast(section => section && section.getBoundingClientRect().top <= bottom + 25)
      const atEnd = window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 2
      setActive((atEnd ? links.at(-1)?.id : current?.id) || links[0].id)
    }
    const dismiss = (event: Event) => {
      if (event.target instanceof Element && (!menu.contains(event.target)
        || (event.type === 'click' && event.target.closest('a')))) {
        menu.open = false
      }
    }
    update()
    menu.addEventListener('toggle', update)
    window.addEventListener('scroll', update, { passive: true })
    window.addEventListener('resize', update)
    document.addEventListener('click', dismiss)
    document.addEventListener('focusin', dismiss)
    return () => {
      menu.removeEventListener('toggle', update)
      window.removeEventListener('scroll', update)
      window.removeEventListener('resize', update)
      document.removeEventListener('click', dismiss)
      document.removeEventListener('focusin', dismiss)
    }
  }, [links])

  return (
    <nav className="issue-nav" ref={nav} aria-label="本期目录">
      <Disclosure className="contents">
        <summary><List size={18} aria-hidden="true" />本期目录</summary>
        <ol>
          {links.map(link => (
            <li key={link.id}>
              <a href={'#' + link.id} aria-current={active === link.id ? 'location' : undefined}>
                <span className="serial">{link.number || '↓'}</span>
                <b>{link.label}</b>
                <span className="toc-title"><Phrase title={link.title} /></span>
              </a>
            </li>
          ))}
        </ol>
      </Disclosure>
      <div className="shortcuts">
        {links.map(link => (
          <a key={link.id} href={'#' + link.id} title={link.title} aria-current={active === link.id ? 'location' : undefined}>
            {link.number && !link.shortcut && <span className="serial">{link.number}</span>}
            {link.shortcut || link.label}
          </a>
        ))}
      </div>
    </nav>
  )
}
