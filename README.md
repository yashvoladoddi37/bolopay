# BoloPay

**Multilingual Voice-to-Payment AI Agent for Indian Merchants**

BoloPay lets local store owners create Pine Labs payment links using natural voice commands in any Indian language. The merchant speaks in Hindi, Hinglish, Kannada, Tamil, or English — the system transcribes, extracts payment details, validates against the store catalog, and generates a hosted checkout link. The customer receives a real payment page supporting UPI, Cards, NetBanking, and Wallets.

---

## How It Works

```
Merchant speaks            Sarvam AI             Claude AI              Pine Labs
(Hindi, Hinglish,    -->   Speech-to-Text   -->  (AWS Bedrock)    -->   Hosted Checkout
 Kannada, Tamil...)        saaras:v3 model       Extracts name,         Creates order with
                           10+ Indian languages  amount, items          line items, returns
                                                 Validates prices       redirect URL
                                                                        |
                                                                        v
                           Sarvam AI         <-- Confirmation       Customer pays via
                           Text-to-Speech        in merchant's      UPI / Card / NetBanking
                           bulbul:v3 model       language
```

### Example

The merchant says:

> "Rahul ko 2 t-shirt ka payment link bhejo, 1400 rupees"

BoloPay:
1. Transcribes the Hinglish audio using Sarvam AI
2. Claude extracts: customer = Rahul, items = 2x T-Shirt, amount = 1400
3. Validates the amount against the store catalog (T-Shirts: Rs 499-999 each)
4. Creates a Pine Labs hosted checkout order with line items
5. Returns the payment link and speaks back a confirmation in Hindi

---

## Features

| Feature | Detail |
|---|---|
| Multilingual Voice Input | Hindi, Hinglish, Kannada, Tamil, Telugu, Bengali, Marathi, Gujarati, Malayalam, English — auto-detected |
| AI-Powered Extraction | Parses messy, real-world merchant speech into structured payment data |
| Price Validation | Flags suspicious amounts using the store's product catalog |
| Pine Labs Integration | Creates hosted checkout orders with line items and redirect URLs |
| Real-Time Pipeline | SSE-streamed visualization of each processing step (STT, LLM, Payment, TTS) |
| Voice Response | Agent confirms back in the merchant's language via Sarvam TTS |
| Status Tracking | Auto-polls Pine Labs for payment status updates |
| Multi-Turn Context | Remembers conversation context within a session |

---

## Tech Stack

| Layer | Technology |
|---|---|
| Backend | Python, FastAPI, Uvicorn |
| Speech-to-Text | Sarvam AI (saaras:v3 — 10+ Indian languages) |
| Text-to-Speech | Sarvam AI (bulbul:v3) |
| LLM | AWS Bedrock — Claude 3 Haiku with tool calling |
| Payments | Pine Labs Plural — Hosted Checkout API |
| Frontend | Single-page HTML/CSS/JS dashboard |

---

## Setup

### Prerequisites

- Python 3.10+
- AWS credentials with Bedrock access
- Sarvam AI API key
- Pine Labs UAT credentials

### Install

```bash
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### Configure

Create a `.env` file:

```
SARVAM_API_KEY=your_sarvam_key
AWS_ACCESS_KEY_ID=your_aws_key
AWS_SECRET_ACCESS_KEY=your_aws_secret
AWS_DEFAULT_REGION=us-east-1
PINELABS_CLIENT_ID=your_client_id
PINELABS_CLIENT_SECRET=your_client_secret
PINELABS_MERCHANT_ID=your_merchant_id
PINELABS_ENV=uat
PINELABS_CALLBACK_URL=https://your-tunnel-url/api/webhook/pinelabs
```

### Run

```bash
./start.sh
```

Or directly:

```bash
uvicorn app:app --host 0.0.0.0 --port 8000 --reload
```

Open `http://localhost:8000`.

---

## API

| Method | Endpoint | Description |
|---|---|---|
| POST | /api/voice/stream | Voice input with SSE pipeline streaming |
| POST | /api/text/stream | Text input with SSE pipeline streaming |
| POST | /api/voice | Voice input (non-streaming) |
| POST | /api/text | Text input (non-streaming) |
| GET | /api/payments | List all payment orders |
| GET | /api/payments/{id}/status | Check order status from Pine Labs |
| GET | /api/payments/refresh-all | Poll all pending orders for status updates |
| POST | /api/payments/{id}/pay | Trigger UPI test payment (UAT only) |
| POST | /api/reset | Reset conversation session |
| POST | /api/webhook/pinelabs | Receive Pine Labs payment callbacks |
| GET | /api/catalog | Get store product catalog |
| GET | /payment/return | Post-checkout return page |

---

## Project Structure

```
bolopay/
  app.py              Backend — agent, STT/TTS, Pine Labs APIs, SSE streaming
  static/
    index.html        Single-page dashboard (chat, pipeline, orders, catalog)
  catalog.json        Store product catalog (StyleBazaar — clothing)
  data.json           Local payment order store
  start.sh            Server start/stop script
  requirements.txt    Python dependencies
  test_bedrock.py     Standalone Bedrock connectivity test
  test_sarvam.py      Standalone Sarvam STT test
  .env                API keys and credentials (not committed)
```

---

## How the Agent Works

The AI agent uses a single system prompt with embedded catalog prices and three tools:

- **create_payment_link** — Creates a Pine Labs hosted checkout order with line items parsed from the description
- **check_payment_status** — Queries Pine Labs for real-time order status
- **list_recent_payments** — Searches local orders by customer name

The agent runs in a loop (up to 3 iterations) where it can chain tool calls — for example, listing payments to find an order ID, then checking its status. Conversation history is maintained per session.

---

## Security Notes

- API keys are stored in `.env` and excluded from version control
- Pine Labs UAT environment is used — no real money is transferred
- Session data is held in memory and cleared on server restart
- The webhook endpoint validates payload structure before processing

---

Built for the Pine Labs Hackathon 2025.

Powered by Sarvam AI, AWS Bedrock, and Pine Labs Plural.
