"""Catalogue matching with calibrated confidence and abstention.

Turns a messy product mention ("parle ji 5 wala", "surf 1kg", "वो लाल वाला बिस्कुट", "MS-0457") into a
catalogue SKU with a probability, or says AMBIGUOUS / NO_MATCH / UNIT_MISSING instead of guessing.
The public API is listed in ``docs/module-contracts.md``; the method is described in README.md.
"""

from thokdesk.matching.calibration import NEVER_ACCEPT, Calibrator, choose_threshold
from thokdesk.matching.features import FEATURE_NAMES
from thokdesk.matching.index import CatalogueIndex
from thokdesk.matching.matcher import MAX_CANDIDATES, PLAUSIBLE_FLOOR, Matcher

__all__ = [
    "FEATURE_NAMES",
    "MAX_CANDIDATES",
    "NEVER_ACCEPT",
    "PLAUSIBLE_FLOOR",
    "Calibrator",
    "CatalogueIndex",
    "Matcher",
    "choose_threshold",
]
