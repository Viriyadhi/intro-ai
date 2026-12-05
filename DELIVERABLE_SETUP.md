# Deliverable Module Setup

## Dependencies

- Python 3.10+
- ReportLab 4.4.9
- Poppler (PDF verification tools)

## Installation

python -m pip install reportlab==4.4.9

For macOS PDF verification:

brew install poppler

## Testing

python -m unittest discover -s tests -v
python main.py
pdfinfo artifacts/demo-001.pdf
pdftotext artifacts/demo-001.pdf -

## Limitations

The renderer currently supports English-compatible
Helvetica characters. Unsupported characters are
rejected explicitly.

Drafting and PDF rendering are separate operations.
No API key is required in fixture mode.
