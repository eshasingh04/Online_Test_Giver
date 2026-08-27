#!/bin/bash
cd "$(dirname "$0")"
echo "Python:"
python3 --version
echo ""
echo "PyMuPDF:"
python3 -c "import pymupdf; print(fitz.__doc__.splitlines()[0] if fitz.__doc__ else 'OK')" 2>&1
echo ""
echo "Starting server..."
python3 app.py
