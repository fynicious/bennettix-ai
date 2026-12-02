# BENNETTIX AI (Smart Campus)

A working prototype of a college helpdesk assistant that answers student questions strictly from approved college notices, the approved academic calendar, and staff-checked FAQs.

## Quick Start

```powershell
cd "C:\Users\Sufiyan Ahmad\.gemini\antigravity\scratch\bennettix-ai"
python server.py
```

Then open `http://127.0.0.1:8765` in your browser.

## Run Automated Tests

```powershell
python -m unittest discover -s tests -v
```

## Features Implemented
- **Student Helpdesk**: Short grounded answers with source notice title and date, or office contact + staff escalation when uncovered.
- **Office Staff Portal**: Publish new approved notices/calendar/FAQs, resolve staff escalations into verified FAQs, and archive outdated notices.
- **Management & Test Cases**: Live metrics (`Verified matching notice %`, `Average answer time`), 5-case verification runner, and a live guardrail reply simulator.
- **Safeguards**: PII redaction before logging, blocking requests/replies revealing another student's marks, blocking invented scholarships, and human-check escalation for conflicting dates or policy exceptions.
