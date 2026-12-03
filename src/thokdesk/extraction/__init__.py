"""Intent and order-line spans: an LLM may propose spans, deterministic code reads the numbers.

Public API (see ``docs/module-contracts.md``): ``extract`` and ``compare_readings``.
``detect_injection`` is exported too, for callers that want the signal on other text
(e.g. a PDF's notes field).
"""

from thokdesk.extraction.compare import compare_readings
from thokdesk.extraction.extract import extract
from thokdesk.extraction.injection import detect_injection

__all__ = ["compare_readings", "detect_injection", "extract"]
