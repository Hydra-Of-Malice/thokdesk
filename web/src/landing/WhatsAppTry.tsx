import { Link } from 'react-router-dom'
import { QRCodeSVG } from 'qrcode.react'
import { ArrowRight } from 'lucide-react'
import { formatPhone, useGuestDemo, waLink } from './guest'

export function WhatsAppTry() {
  const guest = useGuestDemo()
  if (!guest) return null
  const link = waLink(guest)
  return (
    <section className="ld-section wa" id="whatsapp" aria-labelledby="wa-title">
      <div className="wa-grid">
        <div className="wa-copy">
          <h2 id="wa-title">Try it on WhatsApp: you order as a shop, then decide as the seller.</h2>
          <p className="wa-lede">
            Send one message from your phone and you become a demo kirana shop. The reply explains the whole flow. Your order then waits in the
            seller console, which is open to anyone: approve or reject it there and the answer comes back on WhatsApp.
          </p>
          <p className="wa-number num">{formatPhone(guest.number!)}</p>
          <ol className="wa-steps">
            <li>
              Send <b className="num">{guest.join_text}</b>.
            </li>
            <li>Send an order: a typed list, a Hindi voice note or a photo of a handwritten chit.</li>
            <li>Check the priced read-back and tap Yes. If an item is unclear, the desk asks instead of guessing.</li>
            <li>
              Play the seller: open the{' '}
              <Link to="/console/queue" className="ld-link">
                seller console
              </Link>{' '}
              (no sign-in) and approve or reject your order. The answer arrives on WhatsApp.
            </li>
          </ol>
          <div className="wa-ctas">
            <a href={link} className="btn btn-lg btn-approve" target="_blank" rel="noreferrer">
              Open WhatsApp
            </a>
            <Link to="/console/queue" className="btn btn-lg btn-quiet">
              Open the seller console
            </Link>
            <Link to="/demo" className="ld-link">
              Not on WhatsApp? Watch the live demo <ArrowRight aria-hidden />
            </Link>
          </div>
          <p className="wa-note">
            Synthetic distributor. Your number is removed after {guest.ttl_hours} hours, or send STOP.{' '}
            <a href="/privacy" className="ld-link">
              Privacy
            </a>
          </p>
        </div>
        <figure className="wa-qr">
          <QRCodeSVG value={link} size={168} level="M" marginSize={2} bgColor="#ffffff" fgColor="#0a0a0a" title="QR code that opens WhatsApp with the join message" />
          <figcaption>Scan on your phone to open WhatsApp with the message ready.</figcaption>
        </figure>
      </div>
    </section>
  )
}
