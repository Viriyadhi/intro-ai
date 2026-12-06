# Deliverable Module Setup

## Dependencies

- Python 3.10+
- ReportLab 4.4.9
- Poppler (PDF verification tools)

## Installation

python -m pip install -r requirements.txt

For macOS PDF verification:

brew install poppler

## Testing

python -m unittest discover -s tests -v
python main.py
pdfinfo artifacts/demo-001.pdf
pdftotext artifacts/demo-001.pdf -

## Limitations

The renderer embeds ReportLab’s bundled Bitstream Vera Sans font. It accepts WinAnsi text for the English demo and rejects unsupported characters.

Drafting and PDF rendering are separate operations.
No API key is required in fixture mode.
