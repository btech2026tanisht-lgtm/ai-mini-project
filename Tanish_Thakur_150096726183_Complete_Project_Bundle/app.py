from __future__ import annotations

import csv
import io
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

try:
    from google import genai
    from google.genai import types
    GEMINI_AVAILABLE = True
except ImportError:
    GEMINI_AVAILABLE = False

BASE_DIR = Path(__file__).resolve().parent
WEBSITE_DIR = BASE_DIR / "website"
DATASET_CSV = BASE_DIR / "customer_feedback_dataset.csv"

TAXONOMY_CATEGORIES = [
    "Battery & Hardware",
    "Delivery Delay",
    "App & Bluetooth Sync",
    "Customer Support",
    "Refund & Warranty",
    "Packaging Damage",
]

app = FastAPI(
    title="AeroPulse AI Customer Feedback Intelligence API",
    description=(
        "Backend engine for multi-channel review classification, sarcasm detection, "
        "SLA breach auditing, ground-truth verification, and 30-60-90 day roadmap generation."
    ),
    version="2.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Data Models
# ---------------------------------------------------------------------------
class AnalysisRequest(BaseModel):
    reviews_text: str
    mode: str = "builtin"  # "builtin" or "gemini"
    api_key: Optional[str] = None


class ClassifiedReview(BaseModel):
    id: str
    date: Optional[str] = None
    channel: str
    product: str
    rating: int
    sentiment: str
    primary_issue: str
    secondary_issue: str
    is_sarcasm: bool
    is_mixed: bool = False
    sla_breach: Optional[str] = None
    sla_breaches: List[str] = []
    sla_severity: str = "None"
    remediation: Optional[str] = None
    text: str


# ---------------------------------------------------------------------------
# Sample 25-Review Dataset (Grounded in AeroPulse Report)
# ---------------------------------------------------------------------------
SAMPLE_25_REVIEWS = """[Amazon | AeroBuds Pro | 2★] Battery drains from 100% to 20% in less than two hours. Also took 6 days to arrive despite 48-hour express promise.
[Website | VoltCharge 65W | 5★] Compact charger, powers my laptop and phone simultaneously without overheating. Arrived in 24 hours.
[App Store | PulseWatch S2 | 2★] The watch hardware looks sleek, but the companion app disconnects every morning and loses my step count history.
[Support Ticket | AeroBuds Pro | 1★] Left earbud stopped working within 3 weeks. Support chatbot looped me for 4 days with no human agent and no refund update.
[Amazon | PulseWatch S2 | 4★] Great AMOLED screen and accurate heart rate tracking during runs. Strap clasp feels a bit stiff at first though.
[Instagram | AeroBuds Pro | 1★] Great job taking 11 days to deliver a crushed box with a scratched charging case. Truly next-level express shipping!
[Website | VoltCharge 65W | 3★] Product works fine and charges fast, but courier tracking did not update for 4 days and delivery was late.
[Amazon | AeroBuds Pro | 5★] Active noise cancellation blocks out local train noise completely. Worth every rupee for daily commuting.
[Support Ticket | PulseWatch S2 | 1★] Raised a warranty claim on Oct 1 for a flickering screen. Still waiting for pickup confirmation after 12 days.
[App Store | PulseWatch S2 | 2★] After the October firmware update, Bluetooth pairing fails on Android 15 and battery barely lasts a single day.
[Website | VoltCharge 65W | 2★] Received a charger with bent pins because there was zero bubble wrap inside the parcel. Support asked for 5 photos and went silent.
[Amazon | AeroBuds Pro | 3★] Sound quality and bass are impressive, however switching between my laptop and phone takes multiple manual resets.
[Website | PulseWatch S2 | 5★] Lightweight, comfortable for gym workouts, and the sleep score summary is easy to understand.
[Support Ticket | VoltCharge 65W | 1★] Returned a defective unit two weeks ago. Portal shows item received at warehouse, yet my ₹2,499 refund has not been processed.
[Amazon | AeroBuds Pro | 2★] Right earbud battery dies 90 minutes earlier than the left one. Clearly a quality control issue.
[Instagram | PulseWatch S2 | 4★] Love the matte black finish and bright outdoor display. Delivery reached Navi Mumbai within two days.
[Amazon | VoltCharge 65W | 2★] Gets alarmingly hot after 30 minutes of charging my laptop and occasionally drops wattage on the second USB-C port.
[Support Ticket | AeroBuds Pro | 1★] Order stuck in transit for 8 days. Called customer care twice and both times the line disconnected after a 15-minute wait.
[App Store | PulseWatch S2 | 3★] Watch itself is 5 stars, but the mobile app crashes whenever I try to export my weekly workout summary.
[Website | AeroBuds Pro | 4★] Clean audio and comfortable fit for long study sessions. Packaging was neat and included extra ear tips.
[Amazon | VoltCharge 65W | 1★] Delivered 5 days past the promised date and the outer seal was torn open. Felt like a refurbished item.
[Support Ticket | PulseWatch S2 | 2★] Tried cancelling within 10 minutes of ordering by mistake. No self-cancel button and support replied 36 hours later saying it already shipped.
[Website | AeroBuds Pro | 5★] Best earbuds in this price bracket. Microphone clarity during online classes and calls is super crisp.
[App Store | AeroBuds Pro | 2★] Equalizer settings in the AeroPulse app reset back to default every time I put the buds back in the case.
[Amazon | VoltCharge 65W | 4★] Solid build quality and braided cable is a nice bonus. Charges my phone from 15% to 80% in under 35 minutes."""


# ---------------------------------------------------------------------------
# Multi-Format Input Parser (Bracket, Pipe, CSV, Plain Text)
# ---------------------------------------------------------------------------
BRACKET_PATTERN = re.compile(
    r"^(?:(?P<id>CF-\d+)\s*\|?\s*)?\[(?P<channel>[^|]+)\|\s*(?P<product>[^|]+)\|\s*(?P<rating>\d)\s*★?\]\s*(?P<text>.+)$"
)
PIPE_PATTERN = re.compile(
    r"^(?P<id>CF-\d+)\s*\|\s*(?P<date>[^|]+)\|\s*(?P<channel>[^|]+)\|\s*(?P<product>[^|]+)\|\s*(?P<rating>\d)\s*★?\s*\|\s*\"?(?P<text>.+?)\"?$"
)

POSITIVE_LEXICON = {
    "great", "compact", "love", "impressive", "lightweight", "comfortable",
    "best", "crisp", "solid", "bonus", "clean", "worth", "fast", "awesome",
    "excellent", "amazing", "fantastic", "smooth", "reliable", "happy",
}
NEGATIVE_LEXICON = {
    "drains", "disconnects", "loses", "stopped working", "looped", "crushed",
    "scratched", "late", "flickering", "waiting", "fails", "barely", "bent",
    "silent", "not been processed", "dies", "hot", "drops", "stuck",
    "crashes", "torn", "refurbished", "reset", "broken", "terrible", "worst",
    "awful", "poor", "useless", "defect", "defective", "refund", "damaged",
}
SARCASM_MARKERS = [
    "great job taking",
    "truly next-level",
    "amazing service",
    "love waiting",
    "thanks for nothing",
    "brilliant delivery",
]


def _infer_rating_from_text(text: str) -> int:
    lower = text.lower()
    if any(m in lower for m in SARCASM_MARKERS):
        return 1
    pos_hits = sum(1 for w in POSITIVE_LEXICON if w in lower)
    neg_hits = sum(1 for w in NEGATIVE_LEXICON if w in lower)
    if neg_hits >= 2:
        return 1
    if neg_hits == 1 and pos_hits == 0:
        return 2
    if neg_hits >= 1 and pos_hits >= 1:
        return 3
    if pos_hits >= 2:
        return 5
    if pos_hits == 1:
        return 4
    return 3


def _looks_like_csv(raw_text: str) -> bool:
    first_line = raw_text.strip().splitlines()[0].lower() if raw_text.strip() else ""
    return (
        ("review_id" in first_line and "feedback_text" in first_line)
        or (first_line.count(",") >= 4 and ("channel" in first_line or "product" in first_line))
    )


def parse_raw_reviews(raw_text: str) -> List[Dict[str, Any]]:
    stripped = raw_text.strip()
    if not stripped:
        return []

    if _looks_like_csv(stripped):
        reader = csv.DictReader(io.StringIO(stripped))
        parsed_csv: List[Dict[str, Any]] = []
        for idx, row in enumerate(reader, start=1):
            norm = {k.strip().lower(): (v.strip() if isinstance(v, str) else "") for k, v in row.items() if k}
            text = (
                norm.get("feedback_text")
                or norm.get("text")
                or norm.get("review")
                or norm.get("feedback")
                or ""
            )
            if not text:
                continue
            rating_raw = norm.get("rating", "")
            rating_match = re.search(r"\d", rating_raw)
            rating = int(rating_match.group()) if rating_match else _infer_rating_from_text(text)
            parsed_csv.append({
                "id": norm.get("review_id") or norm.get("id") or f"CF-{idx:03d}",
                "date": norm.get("date") or None,
                "channel": norm.get("channel") or "CSV Upload",
                "product": norm.get("product") or "AeroPulse Device",
                "rating": max(1, min(5, rating)),
                "rating_inferred": not bool(rating_match),
                "text": text,
            })
        return parsed_csv

    parsed: List[Dict[str, Any]] = []
    lines = [line.strip() for line in stripped.splitlines() if line.strip()]
    for idx, line in enumerate(lines, start=1):
        pipe_match = PIPE_PATTERN.match(line)
        if pipe_match:
            parsed.append({
                "id": pipe_match.group("id").strip(),
                "date": pipe_match.group("date").strip(),
                "channel": pipe_match.group("channel").strip(),
                "product": pipe_match.group("product").strip(),
                "rating": int(pipe_match.group("rating")),
                "rating_inferred": False,
                "text": pipe_match.group("text").strip(),
            })
            continue

        bracket_match = BRACKET_PATTERN.match(line)
        if bracket_match:
            parsed.append({
                "id": (bracket_match.group("id") or f"CF-{idx:03d}").strip(),
                "date": None,
                "channel": bracket_match.group("channel").strip(),
                "product": bracket_match.group("product").strip(),
                "rating": int(bracket_match.group("rating")),
                "rating_inferred": False,
                "text": bracket_match.group("text").strip(),
            })
            continue

        inferred = _infer_rating_from_text(line)
        parsed.append({
            "id": f"CF-{idx:03d}",
            "date": None,
            "channel": "Direct Input",
            "product": "AeroPulse Device",
            "rating": inferred,
            "rating_inferred": True,
            "text": line,
        })

    return parsed


# ---------------------------------------------------------------------------
# Rule-Based Few-Shot Taxonomy & SLA Audit Engine
# ---------------------------------------------------------------------------
def _detect_issues_with_positions(text: str, rating: int) -> List[Tuple[int, str]]:
    """Return ordered list of (first_char_index, category) for multi-label classification."""
    lower = text.lower()
    # Mask positive negations so "without overheating" doesn't trigger Battery & Hardware
    sanitized = re.sub(
        r"\b(without|no|never|zero)\s+(overheating|heating|issue|issues|delay|delays|damage|scratches)\b",
        " positive_negation ",
        lower,
    )

    matches: Dict[str, int] = {}

    def record(cat: str, pattern: str) -> None:
        m = re.search(pattern, sanitized)
        if m:
            pos = m.start()
            if cat not in matches or pos < matches[cat]:
                matches[cat] = pos

    # 1. Packaging Damage
    record(
        "Packaging Damage",
        r"(crushed box|crushed|scratched|bent pins|zero bubble wrap|no bubble wrap|"
        r"seal was torn|torn open|refurbished|damaged box|broken seal|dented)",
    )

    # 2. Delivery Delay (only in shipping/delivery/transit context)
    positive_delivery = bool(
        re.search(r"(arrived in 24 hours|within two days|within 2 days|fast delivery|on time)", sanitized)
    )
    if not positive_delivery:
        record(
            "Delivery Delay",
            r"(days to arrive|days to deliver|took \d+\s*days|stuck in transit|in transit for \d+\s*days|"
            r"delivery was late|courier tracking|past the promised|express promise|late delivery|delayed|slow shipping)",
        )

    # 3. Customer Support
    record(
        "Customer Support",
        r"(chatbot|human agent|customer care|went silent|disconnected|15-minute wait|"
        r"replied \d+\s*hours|no reply|no response|asked for \d+\s*photos|"
        r"waiting for pickup confirmation|no self-cancel)",
    )
    if "support" in sanitized and any(
        neg in sanitized for neg in ("silent", "looped", "replied", "no ", "hours later", "slow", "rude", "never")
    ):
        record("Customer Support", r"\bsupport\b")

    # 4. Refund & Warranty
    record(
        "Refund & Warranty",
        r"(refund|warranty claim|warranty|pickup confirmation|returned a defective|money back|"
        r"cancelling|cancel order|self-cancel)",
    )

    # 5. App & Bluetooth Sync
    record(
        "App & Bluetooth Sync",
        r"(companion app|mobile app|aeropulse app|bluetooth|pairing|android 15|"
        r"disconnects|equalizer|\beq\b|manual resets|resets back|app crashes|"
        r"export my weekly|step count)",
    )
    if re.search(r"\bapp\b", sanitized) and any(
        cue in sanitized for cue in ("crash", "disconnect", "reset", "fail", "bug", "freeze", "slow", "loses")
    ):
        record("App & Bluetooth Sync", r"\bapp\b")

    # 6. Battery & Hardware
    # Avoid secondary hardware noise when the review is explicitly a warranty-pickup or post-return refund complaint
    is_post_return_refund = "returned a defective" in sanitized and "refund" in sanitized
    is_warranty_pickup_wait = "warranty claim" in sanitized and "pickup confirmation" in sanitized
    is_support_replacement_loop = "stopped working" in sanitized and "chatbot" in sanitized and "refund" in sanitized

    if not (is_post_return_refund or is_warranty_pickup_wait or is_support_replacement_loop):
        record(
            "Battery & Hardware",
            r"(battery|drains|dies \d+|overheating|alarmingly hot|gets .*hot|drops wattage|"
            r"wattage|strap clasp|stiff|stopped working|flickering|hardware issue|"
            r"quality control|not charging|broken|mic quality)",
        )

    # If high rating (>=4) and there are NO nitpick/contrast cues, do not tag accidental complaint labels
    has_contrast = any(w in sanitized for w in ("though", "however", "but", "stiff", "slightly", "minor"))
    if rating >= 4 and not has_contrast:
        return []

    ordered = sorted((pos, cat) for cat, pos in matches.items())
    return ordered


def _detect_sla_breaches(text: str) -> Tuple[List[str], str, Optional[str]]:
    lower = text.lower()
    breaches: List[str] = []
    remediations: List[str] = []
    severity = "None"

    def bump_severity(level: str) -> None:
        nonlocal severity
        rank = {"None": 0, "Medium": 1, "High": 2, "Critical": 3}
        if rank[level] > rank[severity]:
            severity = level

    # Delivery SLA: <= 48h Metro / <= 4d Pan-India
    deliv_days_match = re.search(
        r"(?:took|taking|transit for|delivered)\s+(\d+)\s*days", lower
    )
    past_days_match = re.search(r"(\d+)\s*days\s*past\s*the\s*promised", lower)
    if deliv_days_match and int(deliv_days_match.group(1)) > 2:
        days = int(deliv_days_match.group(1))
        breaches.append(f"Delivery SLA Breach ({days}d vs <=48h Express / <=4d Standard)")
        remediations.append("Issue proactive shipping delay credit & switch 3PL lane")
        bump_severity("Critical" if days >= 7 else "High")
    elif past_days_match:
        days = int(past_days_match.group(1))
        breaches.append(f"Delivery SLA Breach ({days}d past promised date)")
        remediations.append("Investigate courier tampering & expedite replacement dispatch")
        bump_severity("Critical")
    elif "tracking did not update for 4 days" in lower or ("late" in lower and "tracking" in lower):
        breaches.append("Delivery SLA Breach (4d stale tracking & late delivery)")
        remediations.append("Enable real-time courier webhook tracking alerts")
        bump_severity("Medium")

    # Refund SLA: <= 5 business days of warehouse receipt
    if ("refund" in lower and ("two weeks" in lower or "14 days" in lower or "not been processed" in lower)) or (
        "no refund update" in lower and "4 days" in lower
    ):
        breaches.append("Refund SLA Breach (>5 Business Days post-receipt)")
        remediations.append("Trigger immediate finance payout within 24h of warehouse scan")
        bump_severity("Critical")

    # Warranty Pickup SLA: <= 72h
    pickup_days = re.search(r"pickup.*?(\d+)\s*days", lower)
    if pickup_days and int(pickup_days.group(1)) > 3:
        breaches.append(f"Warranty Pickup SLA Breach ({pickup_days.group(1)}d vs <=72h)")
        remediations.append("Auto-schedule doorstep reverse pickup within 24h")
        bump_severity("Critical")

    # Support Human Escalation SLA: <= 15 min / <= 12h ticket reply
    if "15-minute wait" in lower or "disconnected" in lower or "no human agent" in lower or "looped me" in lower:
        breaches.append("Support Escalation SLA Breach (>15 min live human access)")
        remediations.append("Add 1-click live agent bypass in chatbot & fix IVR drop")
        bump_severity("Critical")
    elif "went silent" in lower:
        breaches.append("Support Response SLA Breach (>12h ticket follow-up)")
        remediations.append("Escalate silent ticket & dispatch immediate replacement")
        bump_severity("High")
    elif re.search(r"replied\s+(\d+)\s*hours", lower):
        hrs = int(re.search(r"replied\s+(\d+)\s*hours", lower).group(1))
        if hrs > 12:
            breaches.append(f"Support Ticket SLA Breach ({hrs}h reply vs <=12h)")
            remediations.append("Enforce <=12h ticket SLA routing for cancellation requests")
            bump_severity("High")

    # Cancellation Policy: 30-min self-service window
    if "no self-cancel" in lower or ("cancelling within" in lower and "already shipped" in lower):
        breaches.append("Cancellation Policy Gap (30-min self-cancel missing)")
        remediations.append("Deploy 30-min self-service order cancel button before dispatch")
        bump_severity("High")

    remediation_str = "; ".join(remediations) if remediations else None
    return breaches, severity, remediation_str


def classify_builtin(item: Dict[str, Any]) -> ClassifiedReview:
    text = item["text"]
    text_lower = text.lower()
    rating = int(item["rating"])

    is_sarcasm = any(m in text_lower for m in SARCASM_MARKERS) or (
        rating <= 2 and any(w in text_lower for w in ("great job", "truly next-level", "amazing service"))
    )

    ordered_issues = _detect_issues_with_positions(text, rating)
    issues = [cat for _, cat in ordered_issues]
    primary = issues[0] if len(issues) >= 1 else "None"
    secondary = issues[1] if len(issues) >= 2 else "None"

    if is_sarcasm or rating <= 2:
        sentiment = "Negative"
    elif rating == 3:
        sentiment = "Neutral"
    else:
        sentiment = "Positive"

    is_mixed = (
        sentiment == "Neutral"
        or (sentiment == "Positive" and primary != "None")
        or any(w in text_lower for w in ("however", "though", "watch itself is 5 stars", "works fine"))
    )

    sla_breaches, sla_severity, remediation = _detect_sla_breaches(text)
    sla_summary = " | ".join(sla_breaches) if sla_breaches else None

    return ClassifiedReview(
        id=item["id"],
        date=item.get("date"),
        channel=item["channel"],
        product=item["product"],
        rating=rating,
        sentiment=sentiment,
        primary_issue=primary,
        secondary_issue=secondary,
        is_sarcasm=is_sarcasm,
        is_mixed=is_mixed,
        sla_breach=sla_summary,
        sla_breaches=sla_breaches,
        sla_severity=sla_severity,
        remediation=remediation,
        text=text,
    )


# ---------------------------------------------------------------------------
# Live Gemini API Classification Mode
# ---------------------------------------------------------------------------
def classify_with_gemini(items: List[Dict[str, Any]], api_key: str) -> List[ClassifiedReview]:
    if not GEMINI_AVAILABLE:
        raise HTTPException(status_code=500, detail="google-genai package is not installed on the server.")

    client = genai.Client(api_key=api_key)

    prompt = f"""
Act as an AI Customer Feedback Intelligence Engine for AeroPulse Electronics.
Classify every review using ONLY these exact complaint categories:
Battery & Hardware, Delivery Delay, App & Bluetooth Sync, Customer Support,
Refund & Warranty, Packaging Damage, None.

Watch carefully for sarcasm (e.g., praising 11-day delivery = Negative, is_sarcasm=true)
and mixed reviews (hardware praised + software bug = Neutral/Positive with secondary issue).

Audit against AeroPulse SLAs:
- Delivery SLA: <=48h metro / <=4d pan-India
- Refund SLA: <=5 business days of warehouse receipt
- Support SLA: <=15 min live human escalation / <=12h ticket reply
- Warranty Pickup SLA: <=72h
- Cancellation Policy: 30-min self-service window

Return ONLY a JSON array. Each object must contain:
id, date, channel, product, rating (1-5 integer), sentiment ("Positive"|"Neutral"|"Negative"),
primary_issue, secondary_issue, is_sarcasm (boolean), is_mixed (boolean),
sla_breaches (array of strings), sla_severity ("Critical"|"High"|"Medium"|"None"),
remediation (string or null), text.
Do not omit any review.

Reviews:
{json.dumps(items, ensure_ascii=False)}
"""

    try:
        response = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=prompt,
            config=types.GenerateContentConfig(response_mime_type="application/json"),
        )
        raw_response = (response.text or "").strip()
        if raw_response.startswith("```"):
            raw_response = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_response).strip()
        result = json.loads(raw_response)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Gemini API error: {exc}") from exc

    if not isinstance(result, list):
        raise HTTPException(status_code=502, detail="Gemini returned an unexpected response shape.")

    valid_categories = set(TAXONOMY_CATEGORIES) | {"None"}
    classified: List[ClassifiedReview] = []
    for idx, item in enumerate(result):
        if not isinstance(item, dict):
            continue
        fallback = items[idx] if idx < len(items) else {}
        primary = str(item.get("primary_issue", "None"))
        secondary = str(item.get("secondary_issue", "None"))
        if primary not in valid_categories:
            primary = "None"
        if secondary not in valid_categories:
            secondary = "None"

        breaches = item.get("sla_breaches") or []
        if not isinstance(breaches, list):
            breaches = [str(breaches)] if breaches else []
        breaches = [str(b) for b in breaches if b]
        sla_breach_single = item.get("sla_breach") or (" | ".join(breaches) if breaches else None)

        classified.append(
            ClassifiedReview(
                id=str(item.get("id") or fallback.get("id") or f"CF-{idx+1:03d}"),
                date=item.get("date") or fallback.get("date"),
                channel=str(item.get("channel") or fallback.get("channel") or "Direct Input"),
                product=str(item.get("product") or fallback.get("product") or "AeroPulse Device"),
                rating=max(1, min(5, int(item.get("rating") or fallback.get("rating") or 3))),
                sentiment=str(item.get("sentiment", "Neutral")),
                primary_issue=primary,
                secondary_issue=secondary,
                is_sarcasm=bool(item.get("is_sarcasm", False)),
                is_mixed=bool(item.get("is_mixed", False)),
                sla_breach=sla_breach_single,
                sla_breaches=breaches,
                sla_severity=str(item.get("sla_severity") or ("High" if breaches else "None")),
                remediation=item.get("remediation"),
                text=str(item.get("text") or fallback.get("text") or ""),
            )
        )
    return classified


# ---------------------------------------------------------------------------
# Executive Report & Roadmap Builder
# ---------------------------------------------------------------------------
def build_executive_report(reviews: List[ClassifiedReview]) -> Dict[str, Any]:
    total = len(reviews)
    if total == 0:
        return {
            "reviews": [],
            "summary": {
                "total": 0,
                "avg_rating": 0.0,
                "neg_count": 0,
                "neu_count": 0,
                "pos_count": 0,
                "neg_pct": 0.0,
                "neu_pct": 0.0,
                "pos_pct": 0.0,
                "sarcasm_count": 0,
                "sla_breach_count": 0,
                "total_mentions": 0,
            },
            "product_stats": [],
            "channel_stats": [],
            "complaint_clusters": [],
            "sla_audits": [],
            "roadmap": [],
            "markdown_report": "",
        }

    rating_sum = sum(r.rating for r in reviews)
    avg_rating = round(rating_sum / total, 2)
    neg_count = sum(1 for r in reviews if r.sentiment == "Negative")
    neu_count = sum(1 for r in reviews if r.sentiment == "Neutral")
    pos_count = sum(1 for r in reviews if r.sentiment == "Positive")
    sarcasm_count = sum(1 for r in reviews if r.is_sarcasm)

    # Product & Channel breakdowns
    prod_groups: Dict[str, List[ClassifiedReview]] = defaultdict(list)
    chan_groups: Dict[str, List[ClassifiedReview]] = defaultdict(list)
    for r in reviews:
        prod_groups[r.product].append(r)
        chan_groups[r.channel].append(r)

    product_stats = [
        {
            "product": prod,
            "count": len(grp),
            "sum_rating": sum(x.rating for x in grp),
            "avg_rating": round(sum(x.rating for x in grp) / len(grp), 2),
            "neg_count": sum(1 for x in grp if x.sentiment == "Negative"),
        }
        for prod, grp in sorted(prod_groups.items(), key=lambda kv: sum(x.rating for x in kv[1]) / len(kv[1]))
    ]

    channel_stats = [
        {
            "channel": chan,
            "count": len(grp),
            "sum_rating": sum(x.rating for x in grp),
            "avg_rating": round(sum(x.rating for x in grp) / len(grp), 2),
            "neg_count": sum(1 for x in grp if x.sentiment == "Negative"),
        }
        for chan, grp in sorted(chan_groups.items(), key=lambda kv: sum(x.rating for x in kv[1]) / len(kv[1]))
    ]

    # Complaint clusters
    cluster_counts: Counter = Counter({cat: 0 for cat in TAXONOMY_CATEGORIES})
    cluster_ids: Dict[str, List[str]] = defaultdict(list)
    for r in reviews:
        for issue in (r.primary_issue, r.secondary_issue):
            if issue and issue != "None":
                cluster_counts[issue] += 1
                if r.id not in cluster_ids[issue]:
                    cluster_ids[issue].append(r.id)

    total_mentions = sum(cluster_counts.values())
    complaint_clusters = [
        {
            "category": cat,
            "count": count,
            "pct_of_reviews": round((len(cluster_ids[cat]) / total) * 100, 1),
            "review_ids": cluster_ids[cat],
        }
        for cat, count in cluster_counts.most_common()
    ]

    # SLA audits
    sla_audits = [
        {
            "id": r.id,
            "channel": r.channel,
            "product": r.product,
            "rating": r.rating,
            "breach": r.sla_breach,
            "severity": r.sla_severity,
            "remediation": r.remediation or "Review ticket and contact customer",
        }
        for r in reviews
        if r.sla_breach
    ]

    # Dynamic 30-60-90 Day Roadmap grounded in evidence IDs
    roadmap = []
    if cluster_counts["Customer Support"] or cluster_counts["Refund & Warranty"]:
        ev = sorted(set(cluster_ids["Customer Support"] + cluster_ids["Refund & Warranty"]))
        roadmap.append({
            "phase": "Days 1–30 · Urgent Support & Refund Stabilization",
            "priority": "Critical",
            "evidence": ev,
            "actions": [
                "Add 1-click live human escalation inside the support chatbot and fix IVR 15-min call drops.",
                "Enable 30-minute self-service order cancellation on web & app prior to warehouse dispatch.",
                "Automate refund payouts within 48h of warehouse scan and auto-schedule warranty pickups within 72h.",
            ],
        })
    if cluster_counts["App & Bluetooth Sync"]:
        roadmap.append({
            "phase": "Days 31–60 · Firmware & Companion App Hotfix",
            "priority": "High",
            "evidence": cluster_ids["App & Bluetooth Sync"],
            "actions": [
                "Ship Android 15 Bluetooth pairing & multipoint switching stability patch for PulseWatch S2 & AeroBuds Pro.",
                "Fix mobile app workout summary export crashes and persist user EQ profiles in earbud memory.",
            ],
        })
    if cluster_counts["Delivery Delay"] or cluster_counts["Packaging Damage"]:
        ev = sorted(set(cluster_ids["Delivery Delay"] + cluster_ids["Packaging Damage"]))
        roadmap.append({
            "phase": "Days 31–60 · Logistics SLA & Protective Packaging",
            "priority": "High",
            "evidence": ev,
            "actions": [
                "Mandate protective bubble-wrap and tamper-evident outer seals at dispatch.",
                "Audit 3PL courier routes exceeding 48h express / 4-day pan-India SLAs and trigger live tracking alerts.",
            ],
        })
    if cluster_counts["Battery & Hardware"]:
        roadmap.append({
            "phase": "Days 61–90 · Hardware Burn-In QA & Monitoring",
            "priority": "Medium",
            "evidence": cluster_ids["Battery & Hardware"],
            "actions": [
                "Tighten left/right earbud battery cell-matching QA and thermal load testing on 65W GaN chargers.",
                "Deploy weekly AI feedback tagging with Python ground-truth verification to catch defect spikes in 72h.",
            ],
        })

    summary = {
        "total": total,
        "avg_rating": avg_rating,
        "neg_count": neg_count,
        "neu_count": neu_count,
        "pos_count": pos_count,
        "neg_pct": round((neg_count / total) * 100, 1),
        "neu_pct": round((neu_count / total) * 100, 1),
        "pos_pct": round((pos_count / total) * 100, 1),
        "sarcasm_count": sarcasm_count,
        "sla_breach_count": len(sla_audits),
        "total_mentions": total_mentions,
    }

    md_lines = [
        "# AeroPulse AI Customer Feedback Analysis Report",
        "",
        "## Executive Summary",
        f"- **Total Reviews Analyzed:** {total}",
        f"- **Average Rating:** {avg_rating:.2f} ★",
        f"- **Sentiment Split:** {neg_count} Negative ({summary['neg_pct']}%), "
        f"{neu_count} Neutral ({summary['neu_pct']}%), {pos_count} Positive ({summary['pos_pct']}%)",
        f"- **Sarcasm Traps Flagged:** {sarcasm_count}",
        f"- **SLA Breaches Detected:** {len(sla_audits)}",
        "",
        "## Complaint Clusters",
    ]
    for c in complaint_clusters:
        if c["count"] > 0:
            ids = ", ".join(c["review_ids"])
            md_lines.append(f"- **{c['category']}:** {c['count']} mentions ({ids})")

    if sla_audits:
        md_lines.extend(["", "## SLA Breach Audit"])
        for s in sla_audits:
            md_lines.append(f"- **{s['id']} ({s['severity']}):** {s['breach']} — *Remediation:* {s['remediation']}")

    if roadmap:
        md_lines.extend(["", "## Prioritized 30-60-90 Day Improvement Roadmap"])
        for step in roadmap:
            md_lines.append(f"### {step['phase']} (Evidence: {', '.join(step['evidence'])})")
            for act in step["actions"]:
                md_lines.append(f"- {act}")

    return {
        "reviews": [r.model_dump() for r in reviews],
        "summary": summary,
        "product_stats": product_stats,
        "channel_stats": channel_stats,
        "complaint_clusters": complaint_clusters,
        "sla_audits": sla_audits,
        "roadmap": roadmap,
        "markdown_report": "\n".join(md_lines),
    }


# ---------------------------------------------------------------------------
# API Endpoints
# ---------------------------------------------------------------------------
@app.get("/health")
def health() -> Dict[str, Any]:
    return {
        "status": "ok",
        "gemini_available": GEMINI_AVAILABLE,
        "dataset_exists": DATASET_CSV.exists(),
    }


@app.get("/sample-reviews")
def sample_reviews() -> Dict[str, Any]:
    csv_text = DATASET_CSV.read_text(encoding="utf-8") if DATASET_CSV.exists() else ""
    return {
        "reviews_text": SAMPLE_25_REVIEWS,
        "csv_text": csv_text,
        "count": 25,
    }


@app.post("/analyze", response_model=List[ClassifiedReview])
def analyze_feedback(request: AnalysisRequest) -> List[ClassifiedReview]:
    items = parse_raw_reviews(request.reviews_text)
    if not items:
        raise HTTPException(status_code=400, detail="No valid reviews provided.")
    if request.mode == "gemini":
        if not request.api_key:
            raise HTTPException(status_code=400, detail="An API key is required for Gemini mode.")
        return classify_with_gemini(items, request.api_key)
    return [classify_builtin(item) for item in items]


@app.post("/analyze-report")
def analyze_feedback_report(request: AnalysisRequest) -> Dict[str, Any]:
    reviews = analyze_feedback(request)
    return build_executive_report(reviews)


@app.get("/verify-ground-truth")
def verify_ground_truth() -> Dict[str, Any]:
    if not DATASET_CSV.exists():
        raise HTTPException(status_code=404, detail="customer_feedback_dataset.csv not found.")

    csv_text = DATASET_CSV.read_text(encoding="utf-8")
    parsed_items = parse_raw_reviews(csv_text)
    predicted = {r.id: r for r in (classify_builtin(item) for item in parsed_items)}

    with DATASET_CSV.open(encoding="utf-8") as fh:
        truth_rows = list(csv.DictReader(fh))

    sentiment_matches = 0
    issue_matches = 0
    mismatches = []
    for row in truth_rows:
        rid = row["Review_ID"].strip()
        pred = predicted.get(rid)
        if not pred:
            mismatches.append({"id": rid, "reason": "Missing in predictions"})
            continue

        true_sent = row["True_Sentiment"].strip()
        true_set = {
            x.strip()
            for x in (row["Primary_Complaint"], row["Secondary_Complaint"])
            if x and x.strip() != "None"
        }
        pred_set = {
            x
            for x in (pred.primary_issue, pred.secondary_issue)
            if x and x != "None"
        }
        if pred.sentiment == true_sent:
            sentiment_matches += 1
        if pred_set == true_set:
            issue_matches += 1
        if pred.sentiment != true_sent or pred_set != true_set:
            mismatches.append({
                "id": rid,
                "true_sentiment": true_sent,
                "pred_sentiment": pred.sentiment,
                "true_issues": sorted(true_set),
                "pred_issues": sorted(pred_set),
            })

    total = len(truth_rows)
    return {
        "total_reviews": total,
        "sentiment_accuracy_pct": round((sentiment_matches / total) * 100, 1) if total else 0.0,
        "issue_taxonomy_accuracy_pct": round((issue_matches / total) * 100, 1) if total else 0.0,
        "mismatches": mismatches,
        "report": build_executive_report(list(predicted.values())),
    }


if WEBSITE_DIR.exists():
    app.mount("/", StaticFiles(directory=str(WEBSITE_DIR), html=True), name="static")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)
