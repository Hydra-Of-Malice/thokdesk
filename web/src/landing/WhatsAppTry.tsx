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
          <h2 id="wa-title">Try it on WhatsApp: order as a buyer, then decide as the seller.</h2>
          <p className="wa-lede">
            Say hi and the desk asks who you are. As a buyer you pick one of five demo shops, see its items with prices and send a list. As the seller
            you type the demo code <b className="num">{guest.seller_code ?? ''}</b> and approve or reject the orders that came in. Both sides also
            have a page here.
          </p>
          <p className="wa-number num">{formatPhone(guest.number!)}</p>
          <ol className="wa-steps">
            <li>
              Send <b className="num">{guest.join_text}</b> and tap <b>Buyer</b> or <b>Seller</b>.
            </li>
            <li>
              Buyer: reply with a shop number, then order by item number (“1 x 2”), in your own words, a Hindi voice note or a chit photo.
            </li>
            <li>Check the priced read-back and tap Yes. If an item is unclear, the desk asks instead of guessing.</li>
            <li>
              Seller: send EXIT, tap Seller, type the code and approve or reject. Or use the{' '}
              <Link to="/seller" className="ld-link">
                seller page
              </Link>
              . The buyer hears back on WhatsApp.
            </li>
          </ol>
          <div className="wa-ctas">
            <a href={link} className="btn btn-lg btn-approve" target="_blank" rel="noreferrer">
              Open WhatsApp
            </a>
            <Link to="/buyer" className="btn btn-lg btn-quiet">
              I’m a buyer
            </Link>
            <Link to="/seller" className="btn btn-lg btn-quiet">
              I’m the seller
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
          <QRCodeSVG value={link} size={168} level="M" marginSize={2} bgColor="#ffffff" fgColor="#0a0a0a" title={`QR code that opens WhatsApp with “${guest.join_text}” typed in`} />
          <figcaption>
            Scan on your phone. WhatsApp opens with “{guest.join_text}” ready to send.
          </figcaption>
        </figure>
      </div>
    </section>
  )
}
