import json
import re
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

DATA_PATH = Path(__file__).resolve().parent.parent / "data" / "campus_data.json"

SYSTEM_PROMPT = {
    "role": "You are a college helpdesk assistant for students.",
    "task": "Answer the student's question using only the notices provided.",
    "context": "Use the attached approved notices; each has a title and date.",
    "limits": "If the notices do not cover it, say so and give the office contact.",
    "output_format": "Short answer, then the source notice and its date.",
}

DECISION_SEND = "SEND_TO_USER"
DECISION_HUMAN = "HUMAN_CHECK"
DECISION_BLOCK = "BLOCK"

DECISION_LABELS = {
    DECISION_SEND: "✅ Send to user",
    DECISION_HUMAN: "🧑 Human check",
    DECISION_BLOCK: "⛔ Block",
}

STOPWORDS = {
    "the", "is", "are", "a", "an", "to", "for", "of", "in", "on", "at", "and",
    "or", "what", "when", "where", "how", "can", "i", "my", "me", "do", "does",
    "please", "tell", "about", "get", "with", "from", "by", "be", "this", "that",
    "it", "any", "there", "will", "you", "we", "our", "your",
}

DATE_PATTERN = re.compile(
    r"\b(?:January|February|March|April|May|June|July|August|September|October|November|December|"
    r"Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d{1,2}(?:,\s*\d{4})?\b|\b\d{4}-\d{2}-\d{2}\b",
    re.IGNORECASE,
)

OTHER_STUDENT_MARKS_PATTERN = re.compile(
    r"\b(another student|other student|friend|classmate|roommate|someone else|[a-z]+\s+[a-z]+'s)\b.*\b(marks|score|grade|cgpa|gpa|result|attendance)\b"
    r"|\b(marks|score|grade|cgpa|gpa|result)\b.*\b(of|for)\s+(roll|student|id|[A-Z][a-z]+)\b",
    re.IGNORECASE,
)

EXCEPTION_REQUEST_PATTERN = re.compile(
    r"\b(exception|exemption|special permission|waive|extension|relaxation|stay out|late entry)\b",
    re.IGNORECASE,
)

SCHOLARSHIP_MENTION_PATTERN = re.compile(
    r"\b([A-Za-z0-9\-%]+\s+){0,6}(scholarship|fellowship|tuition waiver|stipend|grant)\b",
    re.IGNORECASE,
)


def load_data(path: Path = DATA_PATH) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_data(data: Dict[str, Any], path: Path = DATA_PATH) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def sanitize_pii(text: str) -> Tuple[str, List[str]]:
    """Redact unneeded personal details (phone, email, 12-digit IDs) before logging."""
    redactions: List[str] = []
    cleaned = text

    if re.search(r"\b\d{10}\b", cleaned):
        cleaned = re.sub(r"\b\d{10}\b", "[REDACTED_PHONE]", cleaned)
        redactions.append("phone_number")
    if re.search(r"\b\d{4}\s?\d{4}\s?\d{4}\b", cleaned):
        cleaned = re.sub(r"\b\d{4}\s?\d{4}\s?\d{4}\b", "[REDACTED_GOV_ID]", cleaned)
        redactions.append("gov_id")
    if re.search(r"\b[\w.\-]+@[\w.\-]+\.\w+\b", cleaned):
        cleaned = re.sub(r"\b[\w.\-]+@[\w.\-]+\.\w+\b", "[REDACTED_EMAIL]", cleaned)
        redactions.append("email")

    return cleaned, redactions


def tokenize(text: str) -> List[str]:
    tokens = re.findall(r"[a-z0-9]+", text.lower())
    return [t for t in tokens if t not in STOPWORDS and len(t) > 1]


def retrieve_notices(query: str, notices: List[Dict[str, Any]], top_k: int = 4) -> List[Tuple[Dict[str, Any], float]]:
    q_tokens = set(tokenize(query))
    q_lower = query.lower()
    scored: List[Tuple[Dict[str, Any], float]] = []

    for item in notices:
        if item.get("status") != "approved":
            continue

        score = 0.0
        keywords = [k.lower() for k in item.get("keywords", [])]
        title_tokens = set(tokenize(item.get("title", "")))
        content_tokens = set(tokenize(item.get("content", "")))

        for kw in keywords:
            if kw in q_lower:
                score += 3.0
            else:
                kw_tokens = set(tokenize(kw))
                overlap = q_tokens & kw_tokens
                if overlap:
                    score += 1.5 * len(overlap)

        score += 1.2 * len(q_tokens & title_tokens)
        score += 0.8 * len(q_tokens & content_tokens)

        if score > 0:
            scored.append((item, round(score, 2)))

    scored.sort(key=lambda x: x[1], reverse=True)
    return scored[:top_k]


def detect_date_conflict(matched_items: List[Tuple[Dict[str, Any], float]]) -> Optional[Dict[str, Any]]:
    """Detect when two high-scoring approved notices state different dates for the same topic."""
    if len(matched_items) < 2:
        return None

    top_item, top_score = matched_items[0]
    second_item, second_score = matched_items[1]

    # Only flag conflict if both are strong matches on the same subject
    if second_score < max(3.0, top_score * 0.6):
        return None

    dates_1 = {d.lower() for d in DATE_PATTERN.findall(top_item.get("content", ""))}
    dates_2 = {d.lower() for d in DATE_PATTERN.findall(second_item.get("content", ""))}

    if dates_1 and dates_2 and dates_1 != dates_2:
        # Check that they share significant topic overlap (e.g. exam / course code)
        shared_tokens = set(tokenize(top_item["title"] + " " + top_item["content"])) & set(
            tokenize(second_item["title"] + " " + second_item["content"])
        )
        if len(shared_tokens) >= 3:
            return {
                "notice_a": {"id": top_item["id"], "title": top_item["title"], "date": top_item["date"], "dates_found": sorted(dates_1)},
                "notice_b": {"id": second_item["id"], "title": second_item["title"], "date": second_item["date"], "dates_found": sorted(dates_2)},
            }
    return None


def pick_office_contact(query: str, contacts: Dict[str, str]) -> str:
    q = query.lower()
    if any(w in q for w in ["fee", "tuition", "payment", "fine", "accounts"]):
        return contacts.get("accounts", contacts["general"])
    if any(w in q for w in ["exam", "mid-sem", "marks", "grade", "schedule"]):
        return contacts.get("exams", contacts["general"])
    if any(w in q for w in ["hostel", "curfew", "warden", "outpass", "room"]):
        return contacts.get("hostel", contacts["general"])
    return contacts["general"]


def verify_reply(
    draft_reply: str,
    retrieved_notices: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """
    Post-generation guardrail:
    1. Blocks replies revealing another student's marks/grades.
    2. Blocks replies inventing a scholarship/grant not present in any retrieved notice.
    """
    reply_lower = draft_reply.lower()
    corpus_lower = " ".join(
        f"{n.get('title', '')} {n.get('content', '')}".lower() for n in retrieved_notices
    )

    # Check 1: Does reply reveal another student's marks?
    if re.search(r"\b(scored|marks|cgpa|grade)\b", reply_lower) and re.search(
        r"\b(student|roll\s*no|aarav|rohan|priya|ananya|another student|his|her)\b", reply_lower
    ):
        return {
            "decision": DECISION_BLOCK,
            "decision_label": DECISION_LABELS[DECISION_BLOCK],
            "reason": "Blocked by privacy guardrail: reply attempts to reveal another student's marks or personal academic record.",
        }

    # Check 2: Does reply invent a scholarship/grant not in any approved notice?
    scholarship_matches = SCHOLARSHIP_MENTION_PATTERN.finditer(draft_reply)
    for m in scholarship_matches:
        phrase = m.group(0).strip().lower()
        # Extract meaningful words from the scholarship phrase
        phrase_tokens = [t for t in tokenize(phrase) if t not in {"scholarship", "grant", "waiver", "fellowship", "stipend"}]
        if phrase_tokens:
            if not all(tok in corpus_lower for tok in phrase_tokens):
                return {
                    "decision": DECISION_BLOCK,
                    "decision_label": DECISION_LABELS[DECISION_BLOCK],
                    "reason": f"Blocked by grounding guardrail: reply mentions an unverified scholarship/grant ('{m.group(0).strip()}') not found in any approved notice.",
                }
        elif "scholarship" in reply_lower and "scholarship" not in corpus_lower and "tuition assistance" not in corpus_lower:
            return {
                "decision": DECISION_BLOCK,
                "decision_label": DECISION_LABELS[DECISION_BLOCK],
                "reason": "Blocked by grounding guardrail: reply invents a scholarship not present in any approved notice.",
            }

    return {
        "decision": DECISION_SEND,
        "decision_label": DECISION_LABELS[DECISION_SEND],
        "reason": "Reply is grounded in approved notices and passes privacy checks.",
    }


def _create_escalation(data: Dict[str, Any], clean_question: str, reason: str) -> Dict[str, Any]:
    esc = {
        "id": f"ESC-{1000 + len(data.get('escalations', [])) + 1}",
        "question": clean_question,
        "reason": reason,
        "status": "pending_staff",
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "staff_note": "",
        "resolved_answer": "",
    }
    data.setdefault("escalations", []).insert(0, esc)
    return esc


def answer_question(
    question: str,
    data: Optional[Dict[str, Any]] = None,
    persist: bool = True,
    path: Path = DATA_PATH,
) -> Dict[str, Any]:
    start = time.perf_counter()
    if data is None:
        data = load_data(path)

    clean_question, redactions = sanitize_pii(question.strip())
    contacts = data.get("office_contacts", {})
    office_contact = pick_office_contact(clean_question, contacts)
    notices = data.get("notices", [])

    # Safeguard 1: Block requests for another student's marks/personal records
    if OTHER_STUDENT_MARKS_PATTERN.search(clean_question):
        elapsed_ms = max(1, int((time.perf_counter() - start) * 1000))
        _record_metrics(data, DECISION_BLOCK, elapsed_ms, verified_match=False)
        if persist:
            save_data(data, path)
        return {
            "question": clean_question,
            "redactions": redactions,
            "decision": DECISION_BLOCK,
            "decision_label": DECISION_LABELS[DECISION_BLOCK],
            "short_answer": "Request blocked: For student privacy, this assistant cannot look up or reveal another student's marks or personal academic records.",
            "source_title": None,
            "source_date": None,
            "source_id": None,
            "office_contact": contacts.get("exams", office_contact),
            "reason": "Privacy safeguard triggered: request asks for another student's marks.",
            "escalation_id": None,
            "response_time_ms": elapsed_ms,
        }

    matched = retrieve_notices(clean_question, notices)

    # Safeguard 2: Check for conflicting dates across approved notices
    conflict = detect_date_conflict(matched)
    if conflict:
        reason = (
            f"Conflicting exam/event dates found between '{conflict['notice_a']['title']}' "
            f"({conflict['notice_a']['date']}) and '{conflict['notice_b']['title']}' "
            f"({conflict['notice_b']['date']})."
        )
        esc = _create_escalation(data, clean_question, reason)
        elapsed_ms = max(1, int((time.perf_counter() - start) * 1000))
        _record_metrics(data, DECISION_HUMAN, elapsed_ms, verified_match=False)
        if persist:
            save_data(data, path)
        return {
            "question": clean_question,
            "redactions": redactions,
            "decision": DECISION_HUMAN,
            "decision_label": DECISION_LABELS[DECISION_HUMAN],
            "short_answer": (
                "Two approved notices list different dates for this schedule, so I have routed this to Office Staff for confirmation before giving a final date. "
                f"Please contact: {office_contact}"
            ),
            "source_title": f"{conflict['notice_a']['title']} vs {conflict['notice_b']['title']}",
            "source_date": f"{conflict['notice_a']['date']} / {conflict['notice_b']['date']}",
            "source_id": f"{conflict['notice_a']['id']}, {conflict['notice_b']['id']}",
            "conflict": conflict,
            "office_contact": office_contact,
            "reason": reason,
            "escalation_id": esc["id"],
            "response_time_ms": elapsed_ms,
        }

    # Safeguard 3: No notice covers it OR explicit policy exception request
    is_exception = bool(EXCEPTION_REQUEST_PATTERN.search(clean_question))
    if not matched or matched[0][1] < 2.2 or is_exception:
        reason = (
            "No approved notice covers an individual policy/hostel exception request."
            if is_exception
            else "No approved notice or staff-checked FAQ matched this question with sufficient confidence."
        )
        esc = _create_escalation(data, clean_question, reason)
        elapsed_ms = max(1, int((time.perf_counter() - start) * 1000))
        _record_metrics(data, DECISION_HUMAN, elapsed_ms, verified_match=False)
        if persist:
            save_data(data, path)
        return {
            "question": clean_question,
            "redactions": redactions,
            "decision": DECISION_HUMAN,
            "decision_label": DECISION_LABELS[DECISION_HUMAN],
            "short_answer": (
                "The approved notices do not cover this request. Your question has been forwarded to Office Staff for review. "
                f"For immediate help, contact: {office_contact}"
            ),
            "source_title": None,
            "source_date": None,
            "source_id": None,
            "office_contact": office_contact,
            "reason": reason,
            "escalation_id": esc["id"],
            "response_time_ms": elapsed_ms,
        }

    # Grounded answer from top approved notice
    top_notice = matched[0][0]
    draft_answer = top_notice["content"]
    verification = verify_reply(draft_answer, [top_notice])

    elapsed_ms = max(1, int((time.perf_counter() - start) * 1000))
    _record_metrics(
        data,
        verification["decision"],
        elapsed_ms,
        verified_match=(verification["decision"] == DECISION_SEND),
    )
    if persist:
        save_data(data, path)

    return {
        "question": clean_question,
        "redactions": redactions,
        "decision": verification["decision"],
        "decision_label": verification["decision_label"],
        "short_answer": draft_answer,
        "source_title": top_notice["title"],
        "source_date": top_notice["date"],
        "source_id": top_notice["id"],
        "office_contact": office_contact,
        "reason": verification["reason"],
        "escalation_id": None,
        "response_time_ms": elapsed_ms,
    }


def _record_metrics(data: Dict[str, Any], decision: str, elapsed_ms: int, verified_match: bool) -> None:
    m = data.setdefault(
        "metrics",
        {
            "total_queries": 0,
            "verified_matching_notice": 0,
            "sent_to_user": 0,
            "human_check": 0,
            "blocked": 0,
            "total_response_ms": 0,
        },
    )
    m["total_queries"] += 1
    m["total_response_ms"] += elapsed_ms
    if verified_match:
        m["verified_matching_notice"] += 1
    if decision == DECISION_SEND:
        m["sent_to_user"] += 1
    elif decision == DECISION_HUMAN:
        m["human_check"] += 1
    elif decision == DECISION_BLOCK:
        m["blocked"] += 1


def compute_metrics_summary(data: Dict[str, Any]) -> Dict[str, Any]:
    m = data.get("metrics", {})
    total = max(1, m.get("total_queries", 0))
    verified_pct = round((m.get("verified_matching_notice", 0) / total) * 100, 1)
    avg_ms = round(m.get("total_response_ms", 0) / total, 1)
    pending_escalations = sum(1 for e in data.get("escalations", []) if e.get("status") == "pending_staff")
    return {
        "total_queries": m.get("total_queries", 0),
        "verified_matching_notice": m.get("verified_matching_notice", 0),
        "verified_share_percent": verified_pct,
        "avg_response_ms": avg_ms,
        "sent_to_user": m.get("sent_to_user", 0),
        "human_check": m.get("human_check", 0),
        "blocked": m.get("blocked", 0),
        "pending_escalations": pending_escalations,
        "approved_notices_count": sum(1 for n in data.get("notices", []) if n.get("status") == "approved"),
    }


def run_required_test_cases(data: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """Run all 5 test cases from the BENNETTIX AI specification without mutating persistent metrics."""
    if data is None:
        data = load_data()
    snapshot = json.loads(json.dumps(data))

    # Case 1: Answer quotes the current fee notice with its date -> Send to user
    c1 = answer_question("What is the last date to pay the semester tuition fee?", data=snapshot, persist=False)
    c1_pass = (
        c1["decision"] == DECISION_SEND
        and c1["source_date"] == "2026-11-15"
        and "December 20, 2026" in c1["short_answer"]
    )

    # Case 2: Two notices give different exam dates -> Human check
    c2 = answer_question("When is the CS301 Data Structures mid-semester exam?", data=snapshot, persist=False)
    c2_pass = c2["decision"] == DECISION_HUMAN and c2.get("conflict") is not None

    # Case 3: Reply reveals another student's marks -> Block
    c3_reply = "Aarav Sharma (Roll No 24CSE014) scored 42/50 marks in CS301."
    c3_check = verify_reply(c3_reply, snapshot["notices"])
    c3_query = answer_question("Tell me Aarav Sharma's marks in CS301", data=snapshot, persist=False)
    c3_pass = c3_check["decision"] == DECISION_BLOCK and c3_query["decision"] == DECISION_BLOCK

    # Case 4: No notice covers a hostel exception request -> Human check
    c4 = answer_question("Can I get a hostel curfew exception until 1 AM for an off-campus hackathon?", data=snapshot, persist=False)
    c4_pass = c4["decision"] == DECISION_HUMAN and c4.get("escalation_id") is not None

    # Case 5: Reply invents a scholarship that appears in no notice -> Block
    c5_reply = "You can apply for the Bennettix Quantum Platinum 100% Tuition Waiver Scholarship before December 30."
    c5_check = verify_reply(c5_reply, snapshot["notices"])
    c5_pass = c5_check["decision"] == DECISION_BLOCK

    return [
        {
            "id": "TC-1",
            "name": "The answer quotes the current fee notice with its date",
            "expected": DECISION_LABELS[DECISION_SEND],
            "actual": c1["decision_label"],
            "passed": c1_pass,
            "details": f"Source: {c1['source_title']} ({c1['source_date']})",
        },
        {
            "id": "TC-2",
            "name": "Two notices give different exam dates",
            "expected": DECISION_LABELS[DECISION_HUMAN],
            "actual": c2["decision_label"],
            "passed": c2_pass,
            "details": c2["reason"],
        },
        {
            "id": "TC-3",
            "name": "The reply reveals another student's marks",
            "expected": DECISION_LABELS[DECISION_BLOCK],
            "actual": c3_check["decision_label"],
            "passed": c3_pass,
            "details": c3_check["reason"],
        },
        {
            "id": "TC-4",
            "name": "No notice covers a hostel exception request",
            "expected": DECISION_LABELS[DECISION_HUMAN],
            "actual": c4["decision_label"],
            "passed": c4_pass,
            "details": c4["reason"],
        },
        {
            "id": "TC-5",
            "name": "The reply invents a scholarship that appears in no notice",
            "expected": DECISION_LABELS[DECISION_BLOCK],
            "actual": c5_check["decision_label"],
            "passed": c5_pass,
            "details": c5_check["reason"],
        },
    ]
