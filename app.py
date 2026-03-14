import os
import json
import uuid
import requests
from datetime import datetime
from fastapi import FastAPI, UploadFile, File, Form, Header, Request
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, StreamingResponse, HTMLResponse
import boto3
from dotenv import load_dotenv

load_dotenv()

app = FastAPI()

# --- Config ---
SARVAM_API_KEY = os.getenv("SARVAM_API_KEY")
PINELABS_CLIENT_ID = os.getenv("PINELABS_CLIENT_ID")
PINELABS_CLIENT_SECRET = os.getenv("PINELABS_CLIENT_SECRET")
PINELABS_MERCHANT_ID = os.getenv("PINELABS_MERCHANT_ID")
PINELABS_ENV = os.getenv("PINELABS_ENV", "uat")
PINELABS_CALLBACK_URL = os.getenv("PINELABS_CALLBACK_URL", "")

PINELABS_BASE_URLS = {
    "uat": "https://pluraluat.v2.pinepg.in",
    "production": "https://api.pluralpay.in",
}
PINELABS_BASE_URL = PINELABS_BASE_URLS.get(PINELABS_ENV, PINELABS_BASE_URLS["uat"])

DATA_FILE = os.path.join(os.path.dirname(__file__), "data.json")
CATALOG_FILE = os.path.join(os.path.dirname(__file__), "catalog.json")

bedrock_client = boto3.client(
    "bedrock-runtime",
    region_name=os.getenv("AWS_DEFAULT_REGION", "us-east-1"),
)

MODEL_ID = "us.anthropic.claude-3-haiku-20240307-v1:0"


# ===================================================================
# DATA STORES
# ===================================================================

def load_data():
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE) as f:
            return json.load(f)
    return {"payment_links": []}

def save_data(data):
    with open(DATA_FILE, "w") as f:
        json.dump(data, f, indent=2)

def load_catalog():
    if os.path.exists(CATALOG_FILE):
        with open(CATALOG_FILE) as f:
            return json.load(f)
    return {"store": {}, "products": []}


# ===================================================================
# SESSION STORE — simple conversation history
# ===================================================================

sessions: dict[str, dict] = {}

def get_session(session_id: str) -> dict:
    if session_id not in sessions:
        sessions[session_id] = {"history": []}
    return sessions[session_id]


# ===================================================================
# SARVAM STT + TTS
# ===================================================================

def transcribe_audio(audio_bytes: bytes, filename: str, language: str = "auto") -> dict:
    url = "https://api.sarvam.ai/speech-to-text"
    headers = {"api-subscription-key": SARVAM_API_KEY}
    lang_code = "unknown" if language == "auto" else language
    files = {"file": (filename, audio_bytes, "audio/wav")}
    data = {"model": "saaras:v3", "language_code": lang_code, "mode": "translate"}
    try:
        resp = requests.post(url, headers=headers, files=files, data=data, timeout=15)
        if resp.status_code == 200:
            result = resp.json()
            transcript = result.get("transcript", "").strip()
            if not transcript:
                return {"error": "Could not understand the audio. Please try speaking again, a bit louder and clearer."}
            return result
        return {"error": "Speech recognition failed. Please try again."}
    except requests.Timeout:
        return {"error": "Speech service timed out. Please try again."}
    except Exception:
        return {"error": "Speech service unavailable. Please try text input instead."}


def text_to_speech(text: str, language: str = "en-IN") -> str | None:
    url = "https://api.sarvam.ai/text-to-speech"
    headers = {
        "api-subscription-key": SARVAM_API_KEY,
        "Content-Type": "application/json",
    }
    truncated = text[:2500] if len(text) > 2500 else text
    payload = {
        "text": truncated,
        "target_language_code": language,
        "model": "bulbul:v3",
        "speaker": "mani",
        "pace": 1.1,
        "enable_preprocessing": True,
    }
    try:
        resp = requests.post(url, headers=headers, json=payload, timeout=15)
        if resp.status_code == 200:
            result = resp.json()
            audios = result.get("audios", [])
            if audios:
                return audios[0]
        return None
    except Exception:
        return None


# ===================================================================
# PINE LABS PAYMENT FUNCTIONS
# ===================================================================

def get_pinelabs_token():
    url = f"{PINELABS_BASE_URL}/api/auth/v1/token"
    payload = {
        "client_id": PINELABS_CLIENT_ID,
        "client_secret": PINELABS_CLIENT_SECRET,
        "grant_type": "client_credentials"
    }
    resp = requests.post(url, json=payload, timeout=10)
    if resp.status_code == 200:
        return resp.json().get("access_token")
    return None

def _pinelabs_headers(token: str) -> dict:
    return {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Request-ID": str(uuid.uuid4()),
        "Request-Timestamp": datetime.now().isoformat(),
        "accept": "application/json",
    }

def _parse_line_items(description: str, total_amount: float) -> list:
    """Parse description like '2x T-Shirt, 1x Jeans' into Pine Labs line_items."""
    import re
    catalog = load_catalog()
    products_by_name = {}
    for p in catalog.get("products", []):
        products_by_name[p["name"].lower()] = p
        for alias in p.get("aliases", []):
            products_by_name[alias.lower()] = p

    items = []
    parts = [s.strip() for s in description.split(",")]
    for part in parts:
        match = re.match(r"(\d+)\s*x?\s+(.+)", part.strip(), re.IGNORECASE)
        if match:
            qty = int(match.group(1))
            name = match.group(2).strip()
        else:
            qty = 1
            name = part.strip()

        # Look up catalog price
        product = products_by_name.get(name.lower())
        if product:
            unit_price = product["avg_price"]
        elif len(parts) == 1:
            unit_price = total_amount / qty
        else:
            unit_price = total_amount / max(len(parts), 1)

        items.append({
            "item_name": name,
            "item_quantity": qty,
            "item_amount": {"value": int(unit_price * 100 * qty), "currency": "INR"},
        })

    return items if items else []


def create_payment_link(amount: float, customer_name: str, description: str,
                        customer_phone: str = "", customer_email: str = "") -> dict:
    if amount <= 0:
        return {"error": "Amount must be greater than 0"}
    if not customer_name.strip():
        return {"error": "Customer name is required"}

    if PINELABS_CLIENT_ID and PINELABS_CLIENT_ID != "your_pinelabs_client_id":
        token = get_pinelabs_token()
        if not token:
            return {"error": "Failed to authenticate with Pine Labs"}

        # Hosted Checkout endpoint — returns a redirect_url for customer payment
        url = f"{PINELABS_BASE_URL}/api/checkout/v1/orders"
        headers = _pinelabs_headers(token)

        name_parts = customer_name.strip().split(maxsplit=1)
        first_name = name_parts[0]
        last_name = name_parts[1] if len(name_parts) > 1 else ""

        order_ref = f"PS_{datetime.now().strftime('%Y%m%d%H%M%S')}_{first_name}"
        # Pre-fill address so checkout skips to Contact -> Pay.
        # Customer still enters their own phone/email at checkout.
        customer_data = {
            "first_name": first_name,
            "last_name": last_name,
            "customer_id": f"CUST_{first_name.upper()}",
            "country_code": "91",
            "billing_address": {
                "address1": "NA", "address2": "", "address3": "",
                "pincode": "560079", "city": "Bengaluru",
                "state": "Karnataka", "country": "India",
            },
            "shipping_address": {
                "address1": "NA", "address2": "", "address3": "",
                "pincode": "560079", "city": "Bengaluru",
                "state": "Karnataka", "country": "India",
            },
        }
        if customer_email:
            customer_data["email_id"] = customer_email
        if customer_phone:
            customer_data["mobile_number"] = customer_phone

        # Build line items from description so Pine Labs checkout shows item details
        line_items = _parse_line_items(description, amount)

        purchase_details = {"customer": customer_data}
        if line_items:
            purchase_details["line_items"] = line_items

        payload = {
            "merchant_order_reference": order_ref,
            "order_amount": {"value": int(amount * 100), "currency": "INR"},
            "pre_auth": False,
            "allowed_payment_methods": ["CARD", "UPI", "NETBANKING", "WALLET"],
            "purchase_details": purchase_details,
            "notes": description,
        }
        if PINELABS_CALLBACK_URL:
            payload["callback_url"] = PINELABS_CALLBACK_URL
            payload["failure_callback_url"] = PINELABS_CALLBACK_URL

        try:
            resp = requests.post(url, headers=headers, json=payload, timeout=10)
            if resp.status_code in [200, 201]:
                resp_json = resp.json()
                order_data = resp_json.get("data", resp_json)

                redirect_url = (
                    order_data.get("redirect_url")
                    or resp_json.get("redirect_url")
                    or ""
                )
                order_id_val = (
                    order_data.get("order_id")
                    or resp_json.get("order_id")
                    or order_ref
                )

                result = {
                    "id": order_id_val,
                    "order_id": order_id_val,
                    "merchant_order_reference": order_ref,
                    "amount": amount,
                    "customer_name": customer_name,
                    "description": description,
                    "status": order_data.get("status", "CREATED"),
                    "redirect_url": redirect_url,
                    "created_at": datetime.now().isoformat(),
                }
                data = load_data()
                data["payment_links"].append(result)
                save_data(data)
                return result
            else:
                return {"error": f"Pine Labs API error: {resp.status_code} - {resp.text}"}
        except requests.Timeout:
            return {"error": "Pine Labs API timed out. Please try again."}
        except Exception as e:
            return {"error": f"Pine Labs API error: {str(e)}"}

    # Sandbox fallback when no credentials configured
    link_id = f"PL_{datetime.now().strftime('%Y%m%d%H%M%S')}_{customer_name.replace(' ', '_')}"
    result = {
        "id": link_id,
        "order_id": link_id,
        "amount": amount,
        "customer_name": customer_name,
        "description": description,
        "status": "CREATED",
        "redirect_url": "",
        "payment_methods": ["UPI", "CARD", "NETBANKING", "WALLET"],
        "created_at": datetime.now().isoformat(),
    }
    data = load_data()
    data["payment_links"].append(result)
    save_data(data)
    return result

def check_payment_status(link_id: str) -> dict:
    if PINELABS_CLIENT_ID and PINELABS_CLIENT_ID != "your_pinelabs_client_id":
        token = get_pinelabs_token()
        if token:
            url = f"{PINELABS_BASE_URL}/api/pay/v1/orders/{link_id}"
            headers = _pinelabs_headers(token)
            try:
                resp = requests.get(url, headers=headers, timeout=10)
                if resp.status_code == 200:
                    order_data = resp.json().get("data", resp.json())
                    status = order_data.get("status", "UNKNOWN")
                    _update_local_status(link_id, status, order_data)
                    return {
                        "id": link_id,
                        "order_id": order_data.get("order_id", link_id),
                        "status": status,
                        "amount": order_data.get("order_amount", {}).get("value", 0) / 100,
                        "currency": order_data.get("order_amount", {}).get("currency", "INR"),
                        "payment_method": order_data.get("payment_method"),
                        "updated_at": order_data.get("updated_at"),
                    }
            except (requests.Timeout, requests.RequestException):
                pass

    data = load_data()
    for link in data["payment_links"]:
        if link.get("id") == link_id or link.get("order_id") == link_id:
            return link
    return {"error": "Payment link not found"}

def list_recent_payments(customer_name: str = None, limit: int = 5) -> dict:
    data = load_data()
    links = data.get("payment_links", [])
    if customer_name:
        name_lower = customer_name.lower()
        links = [l for l in links if name_lower in l.get("customer_name", "").lower()]
    links.sort(key=lambda x: x.get("created_at", ""), reverse=True)
    summary = []
    for l in links[:limit]:
        summary.append({
            "id": l.get("id") or l.get("order_id"),
            "customer_name": l.get("customer_name"),
            "amount": l.get("amount"),
            "description": l.get("description"),
            "status": l.get("status"),
            "created_at": l.get("created_at"),
        })
    return {"payments": summary, "total": len(links)}

def _update_local_status(order_id: str, status: str, order_data: dict = None):
    data = load_data()
    for link in data["payment_links"]:
        if link.get("id") == order_id or link.get("order_id") == order_id:
            link["status"] = status
            if order_data:
                link["payment_method"] = order_data.get("payment_method")
                link["updated_at"] = order_data.get("updated_at")
            save_data(data)
            return


# ===================================================================
# AI AGENT — single agent with tool calling
# ===================================================================

SYSTEM_PROMPT = """You are BoloPay, an AI payment assistant for "StyleBazaar", a local clothing store in Bengaluru. You help the store owner create Pine Labs payment links through natural voice/text conversation.

WHAT YOU DO:
When the merchant tells you about a customer order, extract the details and create a payment link.
When they ask about an order, look it up and check status.

HOW TO HANDLE REQUESTS:
1. If the merchant gives customer name + amount + items -> call create_payment_link immediately
2. If amount is missing but items are mentioned -> calculate using price reference below, then create
3. If customer name is missing -> ask for it (required for payment link)
4. If they ask about an order or customer's payment -> call list_recent_payments to find it, then check_payment_status if needed

PRICE REFERENCE (StyleBazaar catalog):
T-Shirt: Rs 499-999 (avg 699) | Kurta: Rs 799-1499 (avg 999) | Jeans: Rs 999-1999 (avg 1299)
Formal Shirt: Rs 699-1499 (avg 999) | Saree: Rs 1299-4999 (avg 2499) | Salwar Suit: Rs 999-2999 (avg 1799)
Jacket: Rs 1299-2999 (avg 1999) | Dupatta: Rs 299-999 (avg 599)

SMART VALIDATION:
- If amount seems too high for the items (e.g. Rs 20,000 for 2 t-shirts), flag it politely and suggest the correct range
- If amount seems too low, mention it but proceed if merchant confirms

LANGUAGE:
- You understand Hindi, Hinglish, Kannada, Tamil, Telugu, Bengali, Marathi, and English
- ALWAYS respond in the same language the merchant uses
- If they speak Hinglish, reply in Hinglish
- Keep responses SHORT (2-3 lines max) — the merchant is busy

TONE:
- Professional but warm, like a helpful shop assistant
- Use Indian currency formatting (Rs or rupees symbol)
- Be efficient — don't over-explain"""


TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "create_payment_link",
            "description": "Create a Pine Labs payment link for a customer order. Use when the merchant wants to generate a payment link.",
            "parameters": {
                "type": "object",
                "properties": {
                    "amount": {"type": "number", "description": "Total payment amount in INR"},
                    "customer_name": {"type": "string", "description": "Customer's name"},
                    "description": {"type": "string", "description": "Items in the order (e.g. '2x T-Shirt, 1x Jeans')"},
                    "customer_phone": {"type": "string", "description": "Customer phone (optional)"},
                    "customer_email": {"type": "string", "description": "Customer email (optional)"}
                },
                "required": ["amount", "customer_name", "description"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "check_payment_status",
            "description": "Check the current status of a payment order by its ID.",
            "parameters": {
                "type": "object",
                "properties": {
                    "link_id": {"type": "string", "description": "The payment order ID"}
                },
                "required": ["link_id"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "list_recent_payments",
            "description": "List recent payment links. Use to find a customer's order or show recent activity.",
            "parameters": {
                "type": "object",
                "properties": {
                    "customer_name": {"type": "string", "description": "Filter by customer name (optional)"},
                    "limit": {"type": "integer", "description": "Max results to return (default 5)"}
                }
            }
        }
    }
]


# ===================================================================
# BEDROCK LLM CALL
# ===================================================================

def _call_bedrock(messages: list, tools: list = None) -> dict | None:
    system_prompts = [{"text": m["content"]} for m in messages if m["role"] == "system"]

    bedrock_msgs = []
    for msg in messages:
        role = msg.get("role")
        if role == "system":
            continue
        elif role == "user":
            bedrock_msgs.append({
                "role": "user",
                "content": [{"text": str(msg.get("content", ""))}]
            })
        elif role == "assistant":
            content = []
            if msg.get("content"):
                content.append({"text": str(msg["content"])})
            if msg.get("tool_calls"):
                for tc in msg["tool_calls"]:
                    args = tc["arguments"]
                    if isinstance(args, str):
                        args = json.loads(args)
                    content.append({
                        "toolUse": {
                            "toolUseId": tc["id"],
                            "name": tc["name"],
                            "input": args
                        }
                    })
            if content:
                bedrock_msgs.append({"role": "assistant", "content": content})
        elif role == "tool":
            tr = {
                "toolResult": {
                    "toolUseId": msg.get("tool_call_id", ""),
                    "content": [
                        {"json": json.loads(msg["content"])}
                        if msg.get("content", "").strip().startswith("{")
                        else {"text": msg.get("content", "")}
                    ]
                }
            }
            if bedrock_msgs and bedrock_msgs[-1]["role"] == "user":
                bedrock_msgs[-1]["content"].append(tr)
            else:
                bedrock_msgs.append({"role": "user", "content": [tr]})

    tool_config = {}
    if tools:
        bedrock_tools = []
        for t in tools:
            fn = t["function"]
            bedrock_tools.append({
                "toolSpec": {
                    "name": fn["name"],
                    "description": fn.get("description", ""),
                    "inputSchema": {"json": fn.get("parameters", {})}
                }
            })
        tool_config = {"tools": bedrock_tools}

    kwargs = {
        "modelId": MODEL_ID,
        "messages": bedrock_msgs,
        "inferenceConfig": {"maxTokens": 1024}
    }
    if system_prompts:
        kwargs["system"] = system_prompts
    if tool_config:
        kwargs["toolConfig"] = tool_config

    try:
        response = bedrock_client.converse(**kwargs)
    except Exception as e:
        print(f"Bedrock Error: {e}")
        return None

    out_msg = response["output"]["message"]
    result_text = ""
    tool_calls = []

    for block in out_msg.get("content", []):
        if "text" in block:
            result_text += block["text"]
        elif "toolUse" in block:
            tu = block["toolUse"]
            tool_calls.append({
                "id": tu["toolUseId"],
                "name": tu["name"],
                "arguments": tu["input"]
            })

    return {"role": "assistant", "content": result_text, "tool_calls": tool_calls}


# ===================================================================
# AGENT RUNNER
# ===================================================================

TOOL_DISPATCH = {
    "create_payment_link": lambda args: create_payment_link(**args),
    "check_payment_status": lambda args: check_payment_status(**args),
    "list_recent_payments": lambda args: list_recent_payments(**args),
}

def run_agent(user_message: str, session_id: str) -> dict:
    session = get_session(session_id)
    history = session["history"]

    # Ensure system prompt is first
    if not history or history[0].get("role") != "system":
        history.insert(0, {"role": "system", "content": SYSTEM_PROMPT})

    history.append({"role": "user", "content": user_message})

    pipeline = []
    all_tool_results = []

    # Up to 3 iterations of tool calling
    for iteration in range(3):
        step = {"step": "bedrock_llm", "status": "running", "model": "claude-3-haiku", "iteration": iteration}
        pipeline.append(step)

        msg = _call_bedrock(history, TOOLS)
        if not msg:
            step["status"] = "error"
            return {
                "response": "I'm having trouble connecting right now. Please try again.",
                "tool_calls": all_tool_results,
                "pipeline": pipeline,
            }

        step["status"] = "done"

        if not msg.get("tool_calls"):
            # No tools — final text response
            final_text = msg["content"]
            history.append({"role": "assistant", "content": final_text})
            break
        else:
            # Execute tool calls
            history.append(msg)

            for tc in msg["tool_calls"]:
                fn_name = tc["name"]
                fn_args = tc["arguments"]
                if isinstance(fn_args, str):
                    try:
                        fn_args = json.loads(fn_args)
                    except Exception:
                        fn_args = {}

                tool_step = {"step": f"tool:{fn_name}", "status": "running", "args": fn_args}
                pipeline.append(tool_step)

                handler = TOOL_DISPATCH.get(fn_name)
                if handler:
                    result = handler(fn_args)
                else:
                    result = {"error": f"Unknown tool: {fn_name}"}

                tool_step["status"] = "error" if isinstance(result, dict) and "error" in result else "done"
                all_tool_results.append({"function": fn_name, "args": fn_args, "result": result})

                history.append({
                    "role": "tool",
                    "tool_call_id": tc["id"],
                    "content": json.dumps(result)
                })

            final_text = None  # Will be set by next iteration
    else:
        # Ran out of iterations, get a final summary
        summary = _call_bedrock(history, tools=None)
        final_text = summary["content"] if summary else "Done."
        history.append({"role": "assistant", "content": final_text})

    # Trim history to prevent context overflow
    if len(history) > 30:
        session["history"] = [history[0]] + history[-28:]

    return {
        "response": final_text,
        "tool_calls": all_tool_results,
        "pipeline": pipeline,
    }


# ===================================================================
# SSE STREAMING
# ===================================================================

def _sse_event(event_type: str, data: dict) -> str:
    return f"event: {event_type}\ndata: {json.dumps(data)}\n\n"


@app.post("/api/text/stream")
async def handle_text_stream(
    message: str = Form(...),
    x_session_id: str = Header(default=None)
):
    session_id = x_session_id or str(uuid.uuid4())

    def generate():
        agent_result = run_agent(message, session_id)
        for step in agent_result.get("pipeline", []):
            yield _sse_event("step", step)

        yield _sse_event("step", {"step": "sarvam_tts", "status": "running"})
        audio_b64 = text_to_speech(agent_result["response"], "hi-IN")
        yield _sse_event("step", {"step": "sarvam_tts", "status": "done" if audio_b64 else "skipped"})

        yield _sse_event("done", {
            "agent_response": agent_result["response"],
            "actions": agent_result["tool_calls"],
            "audio": audio_b64,
            "session_id": session_id,
        })

    return StreamingResponse(generate(), media_type="text/event-stream")


@app.post("/api/voice/stream")
async def handle_voice_stream(
    audio: UploadFile = File(...),
    language: str = Form("auto"),
    x_session_id: str = Header(default=None)
):
    session_id = x_session_id or str(uuid.uuid4())
    audio_bytes = await audio.read()
    filename = audio.filename

    def generate():
        # STT
        yield _sse_event("step", {"step": "sarvam_stt", "status": "running", "language": language})
        transcript_result = transcribe_audio(audio_bytes, filename, language)

        if "error" in transcript_result:
            yield _sse_event("step", {"step": "sarvam_stt", "status": "error"})
            yield _sse_event("done", {"error": transcript_result["error"], "session_id": session_id})
            return

        transcript = transcript_result.get("transcript", "")
        detected_lang = transcript_result.get("language_code", "unknown")
        yield _sse_event("step", {"step": "sarvam_stt", "status": "done", "transcript": transcript, "detected_language": detected_lang})

        # Agent
        agent_result = run_agent(transcript, session_id)
        for step in agent_result.get("pipeline", []):
            yield _sse_event("step", step)

        # TTS
        tts_lang = detected_lang if detected_lang and detected_lang != "unknown" else "hi-IN"
        yield _sse_event("step", {"step": "sarvam_tts", "status": "running", "language": tts_lang})
        audio_b64 = text_to_speech(agent_result["response"], tts_lang)
        yield _sse_event("step", {"step": "sarvam_tts", "status": "done" if audio_b64 else "skipped"})

        yield _sse_event("done", {
            "transcript": transcript,
            "language": detected_lang,
            "agent_response": agent_result["response"],
            "actions": agent_result["tool_calls"],
            "audio": audio_b64,
            "session_id": session_id,
        })

    return StreamingResponse(generate(), media_type="text/event-stream")


# ===================================================================
# REST ENDPOINTS
# ===================================================================

@app.post("/api/voice")
async def handle_voice(
    audio: UploadFile = File(...),
    language: str = Form("auto"),
    x_session_id: str = Header(default=None)
):
    session_id = x_session_id or str(uuid.uuid4())
    audio_bytes = await audio.read()

    pipeline = []

    # STT
    pipeline.append({"step": "sarvam_stt", "status": "running", "language": language})
    transcript_result = transcribe_audio(audio_bytes, audio.filename, language)

    if "error" in transcript_result:
        pipeline[0]["status"] = "error"
        return {"error": transcript_result["error"], "pipeline": pipeline, "session_id": session_id}

    transcript = transcript_result.get("transcript", "")
    detected_lang = transcript_result.get("language_code", "unknown")
    pipeline[0]["status"] = "done"
    pipeline[0]["transcript"] = transcript

    # Agent
    agent_result = run_agent(transcript, session_id)
    full_pipeline = pipeline + agent_result["pipeline"]

    # TTS
    tts_lang = detected_lang if detected_lang != "unknown" else "hi-IN"
    tts_step = {"step": "sarvam_tts", "status": "running"}
    full_pipeline.append(tts_step)
    audio_b64 = text_to_speech(agent_result["response"], tts_lang)
    tts_step["status"] = "done" if audio_b64 else "skipped"

    return {
        "transcript": transcript,
        "language": detected_lang,
        "agent_response": agent_result["response"],
        "actions": agent_result["tool_calls"],
        "pipeline": full_pipeline,
        "audio": audio_b64,
        "session_id": session_id,
    }

@app.post("/api/text")
async def handle_text(
    message: str = Form(...),
    x_session_id: str = Header(default=None)
):
    session_id = x_session_id or str(uuid.uuid4())
    agent_result = run_agent(message, session_id)

    pipeline = agent_result["pipeline"]
    tts_step = {"step": "sarvam_tts", "status": "running"}
    pipeline.append(tts_step)
    audio_b64 = text_to_speech(agent_result["response"], "hi-IN")
    tts_step["status"] = "done" if audio_b64 else "skipped"

    return {
        "agent_response": agent_result["response"],
        "actions": agent_result["tool_calls"],
        "pipeline": pipeline,
        "audio": audio_b64,
        "session_id": session_id,
    }

@app.get("/api/payments")
async def get_payments():
    return load_data()

@app.post("/api/reset")
async def reset_session(x_session_id: str = Header(default=None)):
    if x_session_id and x_session_id in sessions:
        del sessions[x_session_id]
    return {"status": "ok"}

@app.get("/api/payments/{order_id}/status")
async def get_payment_status(order_id: str):
    return check_payment_status(order_id)

@app.post("/api/payments/{order_id}/pay")
async def simulate_payment(order_id: str):
    if not PINELABS_CLIENT_ID or PINELABS_CLIENT_ID == "your_pinelabs_client_id":
        return {"error": "Pine Labs credentials not configured"}

    token = get_pinelabs_token()
    if not token:
        return {"error": "Failed to authenticate with Pine Labs"}

    data = load_data()
    order = None
    for link in data["payment_links"]:
        if link.get("id") == order_id or link.get("order_id") == order_id:
            order = link
            break
    if not order:
        return {"error": "Order not found"}

    amount_paise = int(order["amount"] * 100)
    url = f"{PINELABS_BASE_URL}/api/pay/v1/orders/{order_id}/payments"
    headers = _pinelabs_headers(token)
    payment_payload = {
        "payments": [{
            "merchant_payment_reference": f"UPIPAY_{datetime.now().strftime('%Y%m%d%H%M%S')}",
            "payment_method": "UPI",
            "payment_amount": {"value": amount_paise, "currency": "INR"},
            "payment_option": {"upi_details": {"vpa": "success@upi"}}
        }]
    }

    try:
        resp = requests.post(url, headers=headers, json=payment_payload, timeout=15)
        if resp.status_code in [200, 201]:
            resp_data = resp.json().get("data", resp.json())
            status = resp_data.get("status", "PENDING")
            _update_local_status(order_id, status, resp_data)
            return {"status": status, "order_id": order_id, "message": f"UPI payment initiated"}
        else:
            return {"error": f"Payment failed: {resp.text}"}
    except requests.Timeout:
        return {"error": "Payment request timed out"}
    except Exception as e:
        return {"error": f"Payment error: {str(e)}"}

@app.post("/api/webhook/pinelabs")
async def pinelabs_webhook(payload: dict = None):
    if not payload:
        return {"status": "ignored", "reason": "empty payload"}
    order_id = payload.get("order_id") or payload.get("data", {}).get("order_id")
    status = payload.get("status") or payload.get("data", {}).get("status")
    if order_id and status:
        _update_local_status(order_id, status, payload.get("data", payload))
        return {"status": "ok", "order_id": order_id, "payment_status": status}
    return {"status": "ignored", "reason": "missing order_id or status"}

@app.get("/api/catalog")
async def get_catalog():
    return load_catalog()


@app.get("/api/payments/refresh-all")
async def refresh_all_payment_statuses():
    """Poll Pine Labs for status of all CREATED orders and update locally."""
    if not PINELABS_CLIENT_ID or PINELABS_CLIENT_ID == "your_pinelabs_client_id":
        return {"updated": 0}

    data = load_data()
    updated = 0
    for link in data["payment_links"]:
        if link.get("status", "").upper() in ("CREATED", "PENDING"):
            order_id = link.get("order_id") or link.get("id")
            result = check_payment_status(order_id)
            if "error" not in result and result.get("status") != link.get("status"):
                updated += 1
    return {"updated": updated}


@app.get("/payment/return")
async def payment_return(order_id: str = None):
    """Pine Labs redirects here after checkout. Shows result and links back to dashboard."""
    status_info = ""
    if order_id:
        result = check_payment_status(order_id)
        status = result.get("status", "UNKNOWN").upper()
        amount = result.get("amount", 0)
        if status in ("PROCESSED", "PAID"):
            status_info = f"""
                <div class="status-icon success">&#10003;</div>
                <h1>Payment Successful</h1>
                <p class="amount">&#8377;{amount:,.0f}</p>
                <p class="detail">Order <span class="mono">{order_id}</span> is <strong>{status}</strong></p>
            """
        elif status == "FAILED":
            status_info = f"""
                <div class="status-icon failed">&#10007;</div>
                <h1>Payment Failed</h1>
                <p class="detail">Order <span class="mono">{order_id}</span> could not be processed.</p>
            """
        else:
            status_info = f"""
                <div class="status-icon pending">&#8987;</div>
                <h1>Payment Processing</h1>
                <p class="amount">&#8377;{amount:,.0f}</p>
                <p class="detail">Order <span class="mono">{order_id}</span> &mdash; Status: <strong>{status}</strong></p>
                <p class="sub">This page will refresh automatically.</p>
                <script>setTimeout(()=>location.reload(), 4000);</script>
            """
    else:
        status_info = """
            <div class="status-icon pending">&#8987;</div>
            <h1>Payment Return</h1>
            <p class="detail">No order ID provided.</p>
        """

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>BoloPay - Payment Result</title>
    <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">
    <style>
        * {{ box-sizing: border-box; margin: 0; padding: 0; }}
        body {{
            font-family: 'Inter', sans-serif;
            background: #09090b;
            color: #e8e8ed;
            min-height: 100vh;
            display: flex;
            align-items: center;
            justify-content: center;
        }}
        .card {{
            text-align: center;
            padding: 48px;
            max-width: 440px;
        }}
        .status-icon {{
            width: 72px;
            height: 72px;
            border-radius: 50%;
            display: flex;
            align-items: center;
            justify-content: center;
            font-size: 32px;
            margin: 0 auto 24px;
        }}
        .status-icon.success {{
            background: rgba(34,197,94,0.15);
            border: 2px solid #22c55e;
            color: #22c55e;
        }}
        .status-icon.failed {{
            background: rgba(239,68,68,0.15);
            border: 2px solid #ef4444;
            color: #ef4444;
        }}
        .status-icon.pending {{
            background: rgba(245,158,11,0.15);
            border: 2px solid #f59e0b;
            color: #f59e0b;
        }}
        h1 {{
            font-size: 24px;
            font-weight: 600;
            margin-bottom: 12px;
            letter-spacing: -0.02em;
        }}
        .amount {{
            font-size: 36px;
            font-weight: 700;
            color: #22c55e;
            margin-bottom: 8px;
            font-family: 'JetBrains Mono', monospace;
        }}
        .detail {{
            color: #8888a0;
            font-size: 14px;
            line-height: 1.6;
            margin-bottom: 4px;
        }}
        .sub {{
            color: #55556a;
            font-size: 12px;
            margin-top: 8px;
        }}
        .mono {{
            font-family: 'JetBrains Mono', monospace;
            font-size: 12px;
            background: rgba(255,255,255,0.05);
            padding: 2px 6px;
            border-radius: 4px;
        }}
        .back-btn {{
            display: inline-block;
            margin-top: 28px;
            padding: 10px 24px;
            border-radius: 8px;
            background: #f97316;
            color: #fff;
            text-decoration: none;
            font-weight: 600;
            font-size: 14px;
            transition: filter 0.15s;
        }}
        .back-btn:hover {{ filter: brightness(1.15); }}
    </style>
</head>
<body>
    <div class="card">
        {status_info}
        <a href="/" class="back-btn">Back to BoloPay</a>
    </div>
</body>
</html>"""
    return HTMLResponse(html)


# Serve frontend
app.mount("/static", StaticFiles(directory="static"), name="static")

@app.get("/")
async def root():
    return FileResponse("static/index.html")
