import clsx from 'clsx'
import { useState } from 'react'

const ITEMS = [
  {
    key: 'text',
    title: 'Texts in any script',
    how: 'Hinglish, Devanagari and English, often in one message. Trade words like peti, dabba and darjan become cases, inners and dozens.',
    reads: ['2 peti Parle-G ₹5', '1 dabba Surf Excel: which pack?'],
  },
  {
    key: 'voice',
    title: 'Hindi voice notes',
    how: 'Two speech models transcribe every note. When their readings differ on a number, the desk asks rather than picks one.',
    reads: ['2 peti Parle-G', '2.5 dozen Lifebuoy = 30 pieces'],
  },
  {
    key: 'chit',
    title: 'Photos of handwritten chits',
    how: 'Shopkeepers photograph the parchi on the counter. OCR reads it, and low-confidence lines go back as questions.',
    reads: ['5 kg Aashirvaad atta', '1 peti Tata namak', 'Clinic Plus: unclear, asked'],
  },
  {
    key: 'pdf',
    title: 'Purchase-order PDFs',
    how: 'Mini-supermarkets send POs with their own item codes. The desk learns each buyer’s codes and maps them to your catalogue.',
    reads: ['SM-0042 → Maggi Masala 70 g, 10 peti', 'SM-0107 → Dalda 1 L, 5 peti'],
  },
] as const

export function Arrivals() {
  const [on, setOn] = useState<string>('chit')
  const active = ITEMS.find((i) => i.key === on) ?? ITEMS[0]

  return (
    <section className="arrivals" id="arrivals" aria-labelledby="arrivals-title">
      <div className="arrivals-head">
        <h2 id="arrivals-title">Shops order the way they always have.</h2>
        <p>Four formats, three scripts, one counter. Pick one up to see what the desk reads from it.</p>
      </div>

      <div className="desk">
        <button className={clsx('obj obj-text', on === 'text' && 'is-on')} onClick={() => setOn('text')} aria-pressed={on === 'text'}>
          <span className="sr-only">WhatsApp text</span>
          <span className="obj-bubble serif">bhaiya 2 peti parle ji 5 wala aur 1 dabba surf bhejo</span>
          <span className="obj-time">9:41</span>
        </button>

        <button className={clsx('obj obj-voice', on === 'voice' && 'is-on')} onClick={() => setOn('voice')} aria-pressed={on === 'voice'}>
          <span className="sr-only">Voice note</span>
          <span className="obj-play" aria-hidden />
          <span className="obj-wave" aria-hidden>
            {Array.from({ length: 28 }, (_, i) => (
              <i key={i} style={{ height: `${18 + Math.abs(Math.sin(i * 2.1) * Math.cos(i * 0.6)) * 80}%` }} />
            ))}
          </span>
          <span className="obj-dur">0:07</span>
        </button>

        <button className={clsx('obj obj-chit', on === 'chit' && 'is-on')} onClick={() => setOn('chit')} aria-pressed={on === 'chit'}>
          <span className="sr-only">Handwritten chit</span>
          <span className="chit-head hand">गुप्ता किराना</span>
          <span className="chit-line hand">आशीर्वाद आटा — 5 kg</span>
          <span className="chit-line hand">tata namak 1 peti</span>
          <span className="chit-line hand">clinic plus ~ ? </span>
          <span className="chit-line hand">मैगी 2 डब्बा</span>
        </button>

        <button className={clsx('obj obj-pdf', on === 'pdf' && 'is-on')} onClick={() => setOn('pdf')} aria-pressed={on === 'pdf'}>
          <span className="sr-only">Purchase order PDF</span>
          <span className="pdf-head">
            <b>Purchase order</b>
            <span>PO-4471</span>
          </span>
          <span className="pdf-row">
            <span>SM-0042</span>
            <span>Maggi Masala 70g</span>
            <span>10 CTN</span>
          </span>
          <span className="pdf-row">
            <span>SM-0107</span>
            <span>Dalda Vanaspati 1L</span>
            <span>5 CTN</span>
          </span>
          <span className="pdf-row is-faint">
            <span>SM-0311</span>
            <span>Surf Excel EW 1kg</span>
            <span>2 CTN</span>
          </span>
        </button>
      </div>

      <div className="reads" aria-live="polite">
        <div>
          <h3>{active.title}</h3>
          <p>{active.how}</p>
        </div>
        <ul>
          {active.reads.map((r) => (
            <li key={r}>{r}</li>
          ))}
        </ul>
      </div>
    </section>
  )
}
