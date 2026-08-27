import io
import json
import os
import re
import socket
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

try:
    import pymupdf
except ImportError:
    pymupdf = None

BASE = Path(__file__).resolve().parent
MAX_UPLOAD = 25 * 1024 * 1024
ALLOWED_EXTENSIONS = {".pdf", ".txt"}


def clean_text(s):
    s = s.replace("\u00ad", "").replace("\r", "")
    lines = []
    for line in s.split("\n"):
        line = re.sub(r"[ \t]+", " ", line).strip()
        lines.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def extract_pdf_text(data):
    if pymupdf is None:
        raise RuntimeError("PyMuPDF is not installed. Install it with: pip install pymupdf")
    doc = pymupdf.open(stream=data, filetype="pdf")
    try:
        # Text only: embedded photos/QR images are deliberately ignored.
        return clean_text("\n".join(page.get_text("text", sort=True) for page in doc))
    finally:
        doc.close()


def remove_noise(text):
    patterns = [
        r"(?im)^\s*margdarshanprep\.com\s*$",
        r"(?im)^\s*margdarshanprep@gmail\.com\s*$",
        r"(?im)^\s*\+91\s*9404109392\s*$",
        r"(?im)^\s*Margdarshan Prep\s*$",
        r"(?im)^\s*www\.margdarshanprep\.com\s*$",
        r"(?im)^\s*Scan QR To Download\s*$",
        r"(?im)^\s*Margarshan APP\s*$",
        r"(?im)^\s*Available for Android & iOS\s*$",
        r"(?im)^\s*Page\s+\d+(?:\s+of\s+\d+)?\s*$",
    ]
    for pat in patterns:
        text = re.sub(pat, "", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def question_markers(text):
    # Deliberately conservative: only explicit question labels are accepted.
    # This prevents ordinary numbered PDF text, page data and image/OCR noise
    # from becoming fake questions.
    return list(re.finditer(r"(?im)^\s*(?:Q\s*|Question\s+)(\d+)\s*[\.:]\s*", text))


def option_matches(chunk):
    matches = list(re.finditer(r"(?im)(?:^|\n)\s*\(([a-e])\)\s*", chunk))
    if len(matches) >= 2:
        return matches
    return list(re.finditer(r"(?:^|\s)\(([a-e])\)\s*", chunk, re.I))


def parse_options(area):
    matches = option_matches(area)
    if len(matches) < 2:
        return [], clean_text(area)
    out = []
    for i, match in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(area)
        value = clean_text(area[match.end():end])
        if value:
            out.append({"key": match.group(1).lower(), "text": value})
    seen = set()
    final = []
    for option in out:
        if option["key"] not in seen:
            seen.add(option["key"])
            final.append(option)
    return final[:5], clean_text(area[:matches[0].start()])


def answer_and_explanation(chunk):
    answer_match = re.search(
        r"(?ims)(?:^|\n)\s*(?:Answer|Ans|Correct\s+Answer)\s*:\s*\(?\s*([a-e])\s*\)?\s*(?=\n|$)",
        chunk,
    )
    if not answer_match:
        return None, "", chunk
    answer = answer_match.group(1).lower()
    before = chunk[:answer_match.start()]
    after = chunk[answer_match.end():]
    explanation_match = re.search(r"(?ims)(?:^|\n)\s*Explanation\s*:\s*", after)
    explanation = clean_text(after[explanation_match.end():]) if explanation_match else ""
    return answer, explanation, before


def direction_contexts(text):
    """Return explicit shared contexts keyed by question number.

    Supports headings such as:
      Directions (1-5):
      Directions (Questions 1-5):
      Read the following passage and answer Questions 1-3.
      Study the following data and answer Q4-Q6.
    """
    contexts = {}
    heading_re = re.compile(
        r"(?ims)^\s*(?:Directions?|Instructions?)\s*(?:\(\s*(?:Questions?\s*)?(\d+)\s*[–-]\s*(\d+)\s*\))?\s*:\s*"
    )
    for match in heading_re.finditer(text):
        after = text[match.end():]
        qmatch = re.search(r"(?im)^\s*(?:Q\s*|Question\s+)(\d+)\s*[\.:]\s*", after)
        if not qmatch:
            continue
        passage = clean_text(after[:qmatch.start()])
        if not passage:
            continue
        first_q = int(qmatch.group(1))
        range_match = re.search(r"\(\s*(?:Questions?\s*)?(\d+)\s*[–-]\s*(\d+)\s*\)", match.group(0), re.I)
        lo, hi = (int(range_match.group(1)), int(range_match.group(2))) if range_match else (first_q, first_q)
        for number in range(lo, hi + 1):
            contexts[number] = passage

    # Common exam wording that does not use a Directions label.
    common_re = re.compile(
        r"(?ims)^\s*(?:Read|Study|Refer to|Consider|Observe)\s+the\s+following.*?\b(?:Questions?|Q)\s*(\d+)\s*(?:to|[-–])\s*(\d+)\s*(?:below|and\s+answer|for\s+the\s+following)?\s*[:.]?\s*"
    )
    for match in common_re.finditer(text):
        passage = clean_text(text[match.end():])
        qmatch = re.search(r"(?im)^\s*(?:Q\s*|Question\s+)(\d+)\s*[\.:]\s*", passage)
        if qmatch:
            passage = clean_text(passage[:qmatch.start()])
        if passage:
            for number in range(int(match.group(1)), int(match.group(2)) + 1):
                contexts[number] = clean_text(match.group(0) + "\n" + passage)
    return contexts


def infer_ungrouped_contexts(text, markers):
    """Conservatively detect a shared paragraph/data block before a question.

    Only prose/data immediately before the first question of a sequence is
    considered, and only when the block clearly looks like a passage/table
    rather than ordinary metadata. This is intentionally conservative.
    """
    inferred = {}
    if not markers:
        return inferred

    # Look at the text before each question marker. If it contains a sizeable
    # paragraph/table and a nearby previous question is absent, associate it
    # with this question and following questions until a new obvious heading.
    for idx, marker in enumerate(markers):
        prefix_start = markers[idx - 1].end() if idx else 0
        prefix = clean_text(text[prefix_start:marker.start()])
        if not prefix:
            continue
        # Remove common section labels, but never remove actual prose.
        prefix = re.sub(r"(?im)^\s*(?:Directions?|Instructions?)\s*:?\s*$", "", prefix).strip()
        if len(prefix) < 180:
            continue
        sentences = len(re.findall(r"[.!?](?:\s|$)", prefix))
        tableish = bool(re.search(r"\b(?:Year|Total|Average|Ratio|Male|Female|Data|Sales|Profit|Marks)\b", prefix, re.I)) and bool(re.search(r"\d", prefix))
        if sentences < 2 and not tableish:
            continue
        # Do not swallow another question-like block.
        if re.search(r"(?im)\b(?:Answer|Explanation)\s*:", prefix):
            continue
        inferred[int(marker.group(1))] = prefix
    return inferred


def parse_questions(text):
    text = remove_noise(clean_text(text))
    markers = question_markers(text)
    if not markers:
        return []

    explicit_context = direction_contexts(text)
    inferred_context = infer_ungrouped_contexts(text, markers)
    raw = []

    for i, marker in enumerate(markers):
        qno = int(marker.group(1))
        end = markers[i + 1].start() if i + 1 < len(markers) else len(text)
        chunk = text[marker.end():end].strip()
        answer, explanation, before_answer = answer_and_explanation(chunk)
        options, pre_options = parse_options(before_answer)
        if len(options) < 2:
            # Non-MCQ text is ignored rather than displayed as a question.
            continue
        raw.append({
            "id": qno,
            "pre": clean_text(pre_options),
            "options": options,
            "answer": answer,
            "explanation": explanation,
        })

    if not raw:
        return []

    # Map context to questions while preserving source order. Explicit
    # Directions/passages always win over heuristic inference.
    result = []
    active_group = None
    for index, record in enumerate(raw):
        qno = record["id"]
        context = explicit_context.get(qno, "")
        if not context:
            context = inferred_context.get(qno, "")

        # Explicit Directions/common-context ranges are already expanded by
        # direction_contexts(), so do not carry them beyond their declared
        # range. This prevents a passage for Q1-Q3 from leaking into Q4.
        if context:
            active_group = context
        else:
            active_group = None

        stem = record["pre"]
        if context and stem.startswith(context):
            stem = clean_text(stem[len(context):])

        # Remove obvious instruction-only fragments from the question stem.
        stem = re.sub(r"(?im)^\s*(?:Directions?|Instructions?)\s*:?\s*", "", stem).strip()

        result.append({
            "id": qno,
            "question": stem or f"Question {qno}",
            "context": context,
            "options": record["options"],
            "answer": record["answer"],
            "explanation": record["explanation"],
            "group": None,
        })

    # Assign stable group IDs. Questions with the same context are one group.
    group_counter = 0
    last_context = None
    for q in result:
        if q["context"]:
            if q["context"] != last_context:
                group_counter += 1
                last_context = q["context"]
            q["group"] = group_counter
        else:
            last_context = None

    # Never sort by question number: the PDF/TXT source order is authoritative.
    return result


class Handler(BaseHTTPRequestHandler):
    server_version = "OfflineExamTest/8.0"

    def _send(self, code=200, ctype="text/html; charset=utf-8", data=b""):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            self._send(data=(BASE / "templates" / "index.html").read_bytes())
        elif path == "/health":
            self._send(ctype="application/json; charset=utf-8", data=b'{"status":"ok"}')
        elif path.startswith("/static/"):
            p = BASE / path.lstrip("/")
            if p.is_file() and BASE in p.parents:
                ctype = {
                    ".css": "text/css; charset=utf-8",
                    ".js": "application/javascript; charset=utf-8",
                    ".html": "text/html; charset=utf-8",
                }.get(p.suffix.lower(), "application/octet-stream")
                self._send(ctype=ctype, data=p.read_bytes())
            else:
                self._send(404, data=b"Not found")
        else:
            self._send(404, data=b"Not found")

    def do_POST(self):
        if urlparse(self.path).path != "/upload":
            self._send(404, "text/plain; charset=utf-8", b"Not found")
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length <= 0 or length > MAX_UPLOAD:
            self._send(413, "application/json; charset=utf-8", json.dumps({"error": "File must be between 1 byte and 25 MB."}).encode())
            return

        ctype = self.headers.get("Content-Type", "")
        if "multipart/form-data" not in ctype.lower():
            self._send(400, "application/json; charset=utf-8", json.dumps({"error": "Use multipart/form-data."}).encode())
            return

        body = self.rfile.read(length)
        boundary_match = re.search(r'boundary=(?:"([^"]+)"|([^;]+))', ctype, flags=re.I)
        if not boundary_match:
            self._send(400, "application/json; charset=utf-8", json.dumps({"error": "Invalid multipart boundary."}).encode())
            return

        boundary = (boundary_match.group(1) or boundary_match.group(2)).encode()
        delimiter = b"--" + boundary
        data = None
        file_name = "upload"

        for part in body.split(delimiter):
            if not part or part.startswith(b"--"):
                continue
            if part.startswith(b"\r\n"):
                part = part[2:]
            elif part.startswith(b"\n"):
                part = part[1:]
            header_end = part.find(b"\r\n\r\n")
            sep_len = 4
            if header_end == -1:
                header_end = part.find(b"\n\n")
                sep_len = 2
            if header_end == -1:
                continue
            headers = part[:header_end].decode("utf-8", errors="replace")
            payload = part[header_end + sep_len:]
            if payload.endswith(b"\r\n"):
                payload = payload[:-2]
            elif payload.endswith(b"\n"):
                payload = payload[:-1]
            if re.search(r'name="pdf"', headers, flags=re.I):
                match = re.search(r'filename="([^"]*)"', headers, flags=re.I)
                if match:
                    file_name = Path(match.group(1)).name
                data = payload
                break

        if data is None:
            self._send(400, "application/json; charset=utf-8", json.dumps({"error": "No PDF/TXT file was received."}).encode())
            return

        try:
            suffix = Path(file_name).suffix.lower()
            if suffix not in ALLOWED_EXTENSIONS:
                raise ValueError("Please upload a PDF or TXT file.")
            if suffix == ".txt":
                text = data.decode("utf-8-sig", errors="replace")
            else:
                text = extract_pdf_text(data)
            questions = parse_questions(text)
            if not questions:
                raise ValueError("No MCQs detected. Use explicit Q1./Q2. question labels and at least two options such as (a), (b), (c), (d).")
            keyed = sum(bool(q.get("answer")) for q in questions)
            grouped = sum(1 for q in questions if q.get("group"))
            result = {
                "title": Path(file_name).stem,
                "questions": questions,
                "question_count": len(questions),
                "keyed_count": keyed,
                "grouped_count": grouped,
                "note": "Source order is preserved. Shared passages/data are grouped when detected. PDF images/photos are ignored; only the PDF text layer is parsed.",
            }
            self._send(200, "application/json; charset=utf-8", json.dumps(result, ensure_ascii=False).encode("utf-8"))
        except Exception as exc:
            self._send(400, "application/json; charset=utf-8", json.dumps({"error": str(exc)}, ensure_ascii=False).encode("utf-8"))


def find_available_port(start=8000, end=8010):
    for port in range(start, end + 1):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise OSError(f"Ports {start}-{end} are all in use.")


def main():
    # Cloud platforms such as Render provide PORT. Local Mac use falls back to
    # an available port and opens the browser automatically.
    cloud_port = os.environ.get("PORT")
    if cloud_port:
        port = int(cloud_port)
        host = "0.0.0.0"
        auto_open = False
    else:
        port = find_available_port()
        host = "127.0.0.1"
        auto_open = True

    server = ThreadingHTTPServer((host, port), Handler)
    url_host = "localhost" if host == "127.0.0.1" else "127.0.0.1"
    url = f"http://{url_host}:{port}"
    print(f"Offline Exam Test v8 running at {url}")
    print("Source order preserved; shared passages/data grouped when detected.")
    print("Press Ctrl+C to stop.")
    if auto_open:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
