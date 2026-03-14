# BoloPay -- Multilingual Voice-to-Payment AI Agent

> **"Bolo aur bhejo"** -- Speak and send. BoloPay turns voice commands in any Indian language into instant Pine Labs payment links.

BoloPay is an AI-powered payment assistant built for Indian merchants. It understands messy, real-world input -- Hinglish voice notes, code-mixed speech, regional languages -- and autonomously creates payment links via **Pine Labs Plural Hosted Checkout**.

---

## How It Works

```
Merchant speaks          Sarvam AI            Claude AI            Pine Labs
(any Indian lang)  --->  STT Engine   --->   (Bedrock)    --->   Hosted Checkout
                         saaras:v3           Extracts name,       Creates order,
                         Transcribes         amount, items        returns payment URL
                         10+ languages       Validates prices     UPI/Card/NetBanking
```

1. Merchant says: *"Rahul ko 2 t-shirt ka link bhejo, 1400 rupees"*
2. Sarvam AI transcribes the Hindi/Hinglish voice to text
3. Claude AI extracts: customer=Rahul, items=2x T-Shirt, amount=1400
4. Pine Labs Plural API creates a hosted checkout order
5. Merchant gets a payment link to share with the customer
6. Sarvam TTS reads back the confirmation in the same language

---

## Key Features

| Feature | Description |
|---|---|
| **Multilingual Voice** | Hindi, Kannada, Tamil, Telugu, Bengali, Marathi, English, Hinglish -- auto-detected |
| **AI Agent** | Extracts payment intent from messy natural language, validates prices against catalog |
| **Pine Labs Integration** | Creates real hosted checkout orders with redirect URLs (UPI, Cards, NetBanking, Wallets) |
| **Live Dashboard** | Real-time pipeline visualization, payment order tracking, status polling |
| **TTS Response** | Agent speaks back confirmation in the merchant's language via Sarvam TTS |
| **Smart Validation** | Flags suspicious amounts (e.g. Rs 20,000 for 2 t-shirts) using store catalog |

---

## Tech Stack

| Layer | Technology |
|---|---|
| **Backend** | Python, FastAPI, Uvicorn |
| **Speech-to-Text** | Sarvam AI -- `saaras:v3` model (10+ Indian languages) |
| **Text-to-Speech** | Sarvam AI -- `bulbul:v3` model |
| **LLM / Agent** | AWS Bedrock -- Claude 3 Haiku with tool calling |
| **Payments** | Pine Labs Plural -- Hosted Checkout API (UAT) |
| **Frontend** | Vanilla HTML/CSS/JS -- Single-page dashboard |

---

## Quick Start

### Prerequisites

- Python 3.10+
- AWS credentials configured (for Bedrock access)
- API keys for: **Sarvam AI**, **Pine Labs** (UAT credentials)

### 1. Install

```bash
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### 2. Configure

Create a `.env` file:

```env
SARVAM_API_KEY=your_sarvam_api_key
AWS_ACCESS_KEY_ID=your_aws_key
AWS_SECRET_ACCESS_KEY=your_aws_secret
AWS_DEFAULT_REGION=us-east-1
PINELABS_CLIENT_ID=your_pinelabs_client_id
PINELABS_CLIENT_SECRET=your_pinelabs_client_secret
PINELABS_MERCHANT_ID=your_merchant_id
PINELABS_ENV=uat
PINELABS_CALLBACK_URL=https://your-tunnel.trycloudflare.com/api/webhook/pinelabs
```

### 3. Run

```bash
./start.sh
# or: uvicorn app:app --host 0.0.0.0 --port 8000 --reload
```

Open **http://localhost:8000** in your browser.

---

## API Endpoints

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/api/voice/stream` | Voice audio -> STT -> Agent -> Payment (SSE) |
| `POST` | `/api/text/stream` | Text message -> Agent -> Payment (SSE) |
| `POST` | `/api/voice` | Voice input (non-streaming) |
| `POST` | `/api/text` | Text input (non-streaming) |
| `GET` | `/api/payments` | List all payment orders |
| `GET` | `/api/payments/{id}/status` | Check order status from Pine Labs |
| `POST` | `/api/payments/{id}/pay` | Trigger UPI test payment (UAT) |
| `POST` | `/api/reset` | Reset conversation session |
| `POST` | `/api/webhook/pinelabs` | Receive Pine Labs payment callbacks |
| `GET` | `/api/catalog` | Get store product catalog |

---

## Example Interactions

**Hinglish voice:**
> "Rahul ko 2 t-shirt ka payment link bhejo, 1400 rupees"
> -> Creates Rs 1,400 payment link for Rahul (2x T-Shirt)

**Hindi voice:**
> "Priya ko ek saree ke liye 2500 rupay ka link bana do"
> -> Creates Rs 2,500 payment link for Priya (1x Saree)

**English text:**
> "Create payment link for Amit, 3 kurtas, total 2997"
> -> Creates Rs 2,997 payment link for Amit (3x Kurta)

**Status check:**
> "Priya ka payment status check karo"
> -> Looks up Priya's order and reports current status

**Smart validation:**
> "Rahul ko 21000 ka link bhejo for 2 t-shirts"
> -> Agent flags: "Rs 21,000 seems high for 2 t-shirts (our range: Rs 499-999 each)"

---

## Project Structure

```
BoloPay/
├── app.py              # FastAPI backend -- agent, STT/TTS, payment APIs
├── static/
│   └── index.html      # Dashboard SPA (voice/text input, chat, payments)
├── catalog.json        # Store product catalog (StyleBazaar clothing)
├── data.json           # Local payment order store
├── start.sh            # Server start/stop script
├── requirements.txt    # Python dependencies
└── .env                # API keys (gitignored)
```

---

## Security

- API keys stored in `.env` (gitignored)
- Pine Labs UAT environment -- no real money moves
- Session data is in-memory only (resets on server restart)
- Webhook endpoint validates payload structure

---

Built for the **Pine Labs Hackathon 2025**
Powered by **Sarvam AI** | **AWS Bedrock** | **Pine Labs Plural**
