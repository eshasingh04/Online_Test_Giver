# Online Exam Test v8

A Python/PyMuPDF web application for turning MCQ PDF/TXT files into an exam simulator.

## v8 improvements

- Online-deployable on Render or similar Python hosts.
- Uses `pymupdf` (not deprecated `fitz`).
- Uses the cloud-provided `PORT` and binds to `0.0.0.0` in hosted environments.
- Local Mac mode still finds a free port and opens the browser.
- `/health` endpoint for hosting health checks.
- PDF images/photos/QR graphics are ignored: only the PDF text layer is parsed.
- Conservative question detection: explicit `Q1.` / `Question 1.` labels plus at least two `(a)`-style options.
- Non-MCQ PDF text is ignored instead of becoming fake questions.
- Source question order is preserved exactly; there is no random shuffling.
- Shared passages/data sets are detected from Directions/common exam wording and conservatively inferred from large passage/data blocks.
- Shared context is attached to consecutive related questions and shown with the question.
- Selecting 20 questions will not cut a detected shared group in half; the selection extends to the end of that group.
- `Answer: (b)` and `Explanation:` are parsed separately from options.
- Automatic scoring, negative marking, accuracy, answer review and result TXT download.
- Answers persist in browser localStorage while the test is running.

## Run locally

```bash
python3 -m pip install -r requirements.txt
python3 app.py
```

Open the printed local URL.

## Deploy to Render

1. Create a GitHub repository and upload the project files.
2. In Render, create a **Web Service** from that repository.
3. Build command:

```text
pip install -r requirements.txt
```

4. Start command:

```text
python app.py
```

5. Render will provide the `PORT` environment variable automatically.
6. The included `render.yaml` can also be used with Render Blueprint deployment.

## Expected question format

```text
Q1. Find the part of the sentence that contains an error.

(a) Neither the manager
(b) nor his assistants
(c) was willing to take responsibility
(d) No error

Answer: (c)

Explanation:
With “neither...nor”, the verb generally agrees with the nearer subject.
```

For a shared set:

```text
Directions (1-3): Study the following data and answer the questions.

[common passage/table/data]

Q1. ...
(a) ...
(b) ...
(c) ...
(d) ...
Answer: (b)

Q2. ...
...

Q3. ...
...
```

The three questions remain together and the shared context is displayed with each one.

## Notes

This is designed for text-based PDFs. A PDF whose questions exist only as scanned images will not be reliably parsed because v8 intentionally does not run OCR on embedded photos/images. For those files, OCR can be added as a future feature.
