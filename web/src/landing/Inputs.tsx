import { FileText, Image, Mic, MessageSquareText } from 'lucide-react'

/** Four ways orders arrive, each shown as the artifact itself and what the desk reads from it. */
export function Inputs() {
  return (
    <section className="ld-section" id="inputs" aria-labelledby="inputs-title">
      <div className="ld-head">
        <h2 id="inputs-title">Shops keep ordering the way they always have.</h2>
        <p>Texts in Hindi, Hinglish and English, voice notes, a photo of the parchi on the counter, a supermarket’s PDF. The desk reads all four into the same order draft.</p>
      </div>

      <div className="in-grid">
        <article className="in-cell">
          <div className="in-art in-art-chat">
            <div className="in-bubble">
              bhaiya 2 peti parle ji 5 wala aur 1 dabba surf bhejo
              <time>9:41</time>
            </div>
            <div className="in-bubble is-deva" lang="hi">
              पिछला वाला ही भेज दो, बस मैगी दो पेटी ज़्यादा
              <time>9:44</time>
            </div>
          </div>
          <h3>
            <MessageSquareText aria-hidden /> Texts
          </h3>
          <p>Hinglish, Devanagari and English, often mixed. Peti, dabba and darjan become cases, inners and dozens.</p>
        </article>

        <article className="in-cell">
          <div className="in-art in-art-voice">
            <div className="in-voice">
              <span className="in-play" aria-hidden />
              <span className="in-wave" aria-hidden>
                {Array.from({ length: 32 }, (_, i) => (
                  <i key={i} style={{ height: `${20 + Math.abs(Math.sin(i * 2.3) * Math.cos(i * 0.5)) * 80}%` }} />
                ))}
              </span>
              <span className="in-dur">0:07</span>
            </div>
            <dl className="in-readings">
              <div>
                <dt>Reading 1</dt>
                <dd lang="hi">दो पेटी पारले और ढाई दर्जन वो साबुन वाला</dd>
              </div>
              <div>
                <dt>Reading 2</dt>
                <dd lang="hi">दो पेटी पारले और ढाई दर्जन वो साबुन वाला</dd>
              </div>
            </dl>
          </div>
          <h3>
            <Mic aria-hidden /> Voice notes
          </h3>
          <p>Two speech models transcribe each note. If they disagree on a number, the desk asks instead of picking one.</p>
        </article>

        <article className="in-cell">
          <div className="in-art in-art-chit">
            <figure className="in-photo">
              <span className="in-photo-head">
                <Image aria-hidden /> chit.jpg
              </span>
              <div className="in-photo-body" lang="hi">
                <span className="in-chit-head">गुप्ता किराना</span>
                <span>आशीर्वाद आटा 5 kg</span>
                <span>tata namak 1 peti</span>
                <span className="is-faint">clinic plus ?</span>
                <span>मैगी 2 डब्बा</span>
              </div>
              <figcaption className="sr-only">Synthetic photo of a handwritten order chit, as the desk reads it</figcaption>
            </figure>
            <span className="in-flag">Line 3 unclear, asked the shop</span>
          </div>
          <h3>
            <Image aria-hidden /> Chit photos
          </h3>
          <p>OCR reads the handwritten parchi. Lines it cannot read with confidence go back to the shop as questions.</p>
        </article>

        <article className="in-cell">
          <div className="in-art in-art-pdf">
            <div className="in-pdf">
              <div className="in-pdf-head">
                <strong>Purchase order</strong>
                <code>PO-4471</code>
              </div>
              <table>
                <tbody>
                  <tr>
                    <td>SM-0042</td>
                    <td>Maggi Masala 70g</td>
                    <td>10 CTN</td>
                  </tr>
                  <tr>
                    <td>SM-0107</td>
                    <td>Dalda Vanaspati 1L</td>
                    <td>5 CTN</td>
                  </tr>
                  <tr>
                    <td>SM-0311</td>
                    <td>Surf Excel EW 1kg</td>
                    <td>2 CTN</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>
          <h3>
            <FileText aria-hidden /> PDF orders
          </h3>
          <p>Mini-supermarkets use their own item codes. The desk learns each buyer’s codes and maps them to your catalogue.</p>
        </article>
      </div>
    </section>
  )
}
