# Hosted demo walkthrough

Open [ThokDesk web chat](https://thokdesk.pallabdas.me/chat). In the browser's HTTP Basic
prompt, use any username and enter the owner token provided by the demo host as the password.
Use **Chat as** to choose a shop and paste the corresponding message below. The chat runs the
same order pipeline as WhatsApp.

Try the Sharma order first. Check the items, quantities and total, then tap **Haan, sahi hai**.
Switch **Chat as** to **Owner (approvals)** and tap **Approve** on the order card. Switch back to
Sharma General Store to see the confirmation. You can also see the order in the
[owner dashboard](https://thokdesk.pallabdas.me/owner).

## Messages to try

| Chat as | Copy and paste | Expected reply or outcome |
|---|---|---|
| Sharma General Store | `lifebuoy 10 wala 1 peti, maggi masala 70 gram 3 peti` | Hinglish read-back for one case of Lifebuoy 41 g and three cases of Maggi Masala 70 g. The total is ₹4,322 and the shop can confirm the draft. |
| Gupta Kirana Store | `टॉप रामेन 1 पेटी, लाइफबॉय 100 ग्राम 2 पेटी` | A Hindi read-back asks the shop to confirm one case of Top Ramen Curry 70 g and two cases of Lifebuoy 100 g. |
| Aggarwal Provision Store | `clinic plus 1 rupay 1 peti, bourbon 30 wala 2 peti` | Credit hold. The reply shows ₹11,656 in overdue payments and asks the shop to pay before dispatch. |
| Khan General Store | `2 peti haldiram bhujia 1 kg` | Part-fill. The desk offers one case of Haldiram's Aloo Bhujia 1 kg and explains that only 12 packs are available. |
| Bansal Traders | `40 peti monaco ₹128 lagao` | The price negotiation quotes ₹128.50 per case of Monaco Classic 75 g, with a conditional ₹128 offer for UPI payment on delivery. |
| Malhotra Stores | `1 peti fortune tel` | Fortune sells several oils, but this shop nearly always buys one, so the desk uses its history and reads back Fortune Kachi Ghani Mustard Oil 5 L for the shop to confirm. |
| Yadav Kirana | `munch 10 wala 2 dabba, wheel 500 gram 2 peti` | Credit hold. The reply shows the ₹46,000 outstanding balance and says the new order is on hold. |
| Chauhan General Store | `tide 500 gram 2 peti, kurkure masala 10 wala 2 peti` | The draft includes two cases of Kurkure Masala Munch 55 g and reports that Tide Plus 500 g is out of stock. |
| Jain Super Store | `oreo 10 wala 1 peti, coke 750 2 peti` | The read-back shows one case of Oreo Original 46 g and two cases of Coca-Cola 750 ml. Leave this draft open for the next message. |
| Jain Super Store | `cancel order` | The desk directs you to the read-back buttons. Tap **Cancel** on the previous card and look for the cancellation confirmation. |
| Jain Super Store | `1 peti fortune tel` | Jain Super Store has no usual Fortune oil, so the desk asks which one it means and offers Fortune Kachi Ghani Mustard Oil 1 L and 5 L and Fortune Refined Soyabean Oil 15 L. |

The walkthrough uses the synthetic shops, catalogue, prices, credit and stock in
[`data/seed`](../data/seed). These messages and button taps were checked through the offline app
in `fake` provider mode against fresh seed data. Open orders, changed stock or updated shop
balances on the hosted demo can change the replies.

To repeat the checks locally, run `THOKDESK_PROVIDER_MODE=fake uv run pytest tests/app/test_hosted_demo.py`.
