import json
import mimetypes
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from app.assistant import (
    SYSTEM_PROMPT,
    answer_question,
    compute_metrics_summary,
    load_data,
    run_required_test_cases,
    save_data,
    verify_reply,
)

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"


class BennettixHandler(BaseHTTPRequestHandler):
    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length > 0 else b"{}"
        return json.loads(raw.decode("utf-8"))

    def _serve_file(self, file_path: Path) -> None:
        if not file_path.exists() or not file_path.is_file():
            self.send_error(404, "Not Found")
            return
        mime, _ = mimetypes.guess_type(str(file_path))
        content = file_path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", f"{mime or 'application/octet-stream'}; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, format: str, *args) -> None:
        # Keep console output clean
        return

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/" or path == "/index.html":
            self._serve_file(STATIC_DIR / "index.html")
            return

        if path.startswith("/static/"):
            rel = path[len("/static/"):]
            target = (STATIC_DIR / rel).resolve()
            if STATIC_DIR.resolve() in target.parents:
                self._serve_file(target)
                return
            self.send_error(403, "Forbidden")
            return

        if path == "/api/overview":
            data = load_data()
            self._send_json(
                200,
                {
                    "system_prompt": SYSTEM_PROMPT,
                    "notices": data.get("notices", []),
                    "escalations": data.get("escalations", []),
                    "office_contacts": data.get("office_contacts", {}),
                    "metrics": compute_metrics_summary(data),
                },
            )
            return

        if path == "/api/test-cases":
            data = load_data()
            results = run_required_test_cases(data)
            self._send_json(200, {"results": results})
            return

        self.send_error(404, "Endpoint not found")

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        try:
            body = self._read_json()
        except json.JSONDecodeError:
            self._send_json(400, {"error": "Invalid JSON payload"})
            return

        if path == "/api/ask":
            question = str(body.get("question", "")).strip()
            if not question:
                self._send_json(400, {"error": "Question is required."})
                return
            data = load_data()
            result = answer_question(question, data=data, persist=True)
            self._send_json(
                200,
                {
                    "result": result,
                    "metrics": compute_metrics_summary(data),
                    "escalations": data.get("escalations", []),
                },
            )
            return

        if path == "/api/notices":
            title = str(body.get("title", "")).strip()
            date = str(body.get("date", "")).strip()
            content = str(body.get("content", "")).strip()
            if not title or not date or not content:
                self._send_json(400, {"error": "Title, date, and content are required."})
                return

            data = load_data()
            notice_type = str(body.get("type", "notice")).strip() or "notice"
            department = str(body.get("department", "Academic & Student Helpdesk Office")).strip()
            raw_kw = str(body.get("keywords", ""))
            keywords = [k.strip().lower() for k in raw_kw.split(",") if k.strip()]
            if not keywords:
                keywords = [w.lower() for w in title.split() if len(w) > 3][:6]

            new_id = f"NOT-2026-{len(data.get('notices', [])) + 45:03d}"
            new_notice = {
                "id": new_id,
                "type": notice_type,
                "title": title,
                "date": date,
                "department": department,
                "status": "approved",
                "keywords": keywords,
                "content": content,
            }
            data.setdefault("notices", []).insert(0, new_notice)
            save_data(data)
            self._send_json(
                201,
                {
                    "notice": new_notice,
                    "notices": data["notices"],
                    "metrics": compute_metrics_summary(data),
                },
            )
            return

        if path == "/api/notices/toggle":
            notice_id = str(body.get("id", "")).strip()
            data = load_data()
            for n in data.get("notices", []):
                if n.get("id") == notice_id:
                    n["status"] = "archived" if n.get("status") == "approved" else "approved"
                    save_data(data)
                    self._send_json(
                        200,
                        {
                            "notice": n,
                            "notices": data["notices"],
                            "metrics": compute_metrics_summary(data),
                        },
                    )
                    return
            self._send_json(404, {"error": "Notice not found"})
            return

        if path == "/api/escalations/resolve":
            esc_id = str(body.get("id", "")).strip()
            resolved_answer = str(body.get("resolved_answer", "")).strip()
            publish_faq = bool(body.get("publish_faq", True))
            if not esc_id or not resolved_answer:
                self._send_json(400, {"error": "Escalation ID and resolved answer are required."})
                return

            data = load_data()
            target = None
            for esc in data.get("escalations", []):
                if esc.get("id") == esc_id:
                    esc["status"] = "resolved"
                    esc["resolved_answer"] = resolved_answer
                    esc["staff_note"] = str(body.get("staff_note", "Verified by Office Staff")).strip()
                    target = esc
                    break

            if not target:
                self._send_json(404, {"error": "Escalation not found"})
                return

            if publish_faq:
                faq_id = f"FAQ-2026-{len(data.get('notices', [])) + 10:03d}"
                kw = [w.lower() for w in target["question"].replace("?", "").split() if len(w) > 3][:8]
                data.setdefault("notices", []).insert(
                    0,
                    {
                        "id": faq_id,
                        "type": "faq",
                        "title": f"Staff-Checked FAQ: {target['question'][:60]}",
                        "date": str(body.get("date", "2026-12-02")),
                        "department": "Academic & Student Helpdesk Office",
                        "status": "approved",
                        "keywords": kw,
                        "content": resolved_answer,
                    },
                )

            save_data(data)
            self._send_json(
                200,
                {
                    "escalation": target,
                    "escalations": data.get("escalations", []),
                    "notices": data.get("notices", []),
                    "metrics": compute_metrics_summary(data),
                },
            )
            return

        if path == "/api/verify-reply":
            draft_reply = str(body.get("reply", "")).strip()
            data = load_data()
            approved = [n for n in data.get("notices", []) if n.get("status") == "approved"]
            result = verify_reply(draft_reply, approved)
            self._send_json(200, {"verification": result})
            return

        self.send_error(404, "Endpoint not found")


def run_server(port: int = 8765) -> None:
    server = ThreadingHTTPServer(("127.0.0.1", port), BennettixHandler)
    print(f"BENNETTIX AI Smart Campus running at http://127.0.0.1:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down BENNETTIX AI server...")
        server.server_close()


if __name__ == "__main__":
    port_arg = int(os.environ.get("PORT", sys.argv[1] if len(sys.argv) > 1 else 8765))
    run_server(port_arg)
