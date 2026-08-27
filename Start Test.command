#!/bin/bash
cd "$(dirname "$0")"
if ! python3 -c "import pymupdf" >/dev/null 2>&1; then
  echo "PyMuPDF is not installed. Installing it now..."
  python3 -m pip install pymupdf
fi
echo ""
echo "Starting Offline Exam Test..."
echo "Open the URL printed below in your browser."
echo "Keep this Terminal window open while using the test."
python3 app.py
