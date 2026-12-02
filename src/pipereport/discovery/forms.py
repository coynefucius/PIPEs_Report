"""Form sets for discovery (SPEC §5.1)."""

from __future__ import annotations

# Every form the daily index sweep records (amendments included).
SWEEP_FORMS: set[str] = {
    "8-K", "8-K/A", "6-K", "6-K/A",
    "NT 10-K", "NT 10-Q", "NT 20-F", "NT 10-K/A", "NT 10-Q/A", "NT 20-F/A",
    "15-12B", "15-12G", "15-12B/A", "15-12G/A", "25-NSE", "25", "25/A", "EFFECT",
    "S-1", "S-1/A", "F-1", "F-1/A", "S-3", "S-3/A", "F-3", "F-3/A", "S-1MEF", "F-1MEF", "S-3MEF", "S-3ASR", "F-3ASR",
    "424B1", "424B2", "424B3", "424B4", "424B5", "424B7",
    "S-4", "S-4/A", "F-4", "F-4/A", "PREM14A", "DEFM14A", "DEF 14A", "PRE 14A", "DEFA14A", "425",
    "D", "D/A",
    "SC 13D", "SC 13D/A", "SC 13G", "SC 13G/A", "SCHEDULE 13D", "SCHEDULE 13D/A", "SCHEDULE 13G", "SCHEDULE 13G/A",
    "10-Q", "10-K", "10-Q/A", "10-K/A", "20-F", "20-F/A",
}

# Forms whose filers get an issuer profile (submissions JSON) during the sweep.
ISSUER_PROFILE_FORMS: set[str] = {
    "8-K", "8-K/A", "6-K", "6-K/A", "S-1", "S-1/A", "F-1", "F-1/A", "S-3", "S-3/A", "F-3", "F-3/A",
    "424B1", "424B3", "424B4", "424B5", "424B7", "S-4", "S-4/A", "F-4", "F-4/A", "PREM14A", "DEFM14A",
    "425", "EFFECT", "25-NSE", "NT 10-K", "NT 10-Q", "NT 20-F",
}

OFFERING_PROSPECTUS = {"424B1", "424B4", "424B5", "424B7"}
RESALE_PROSPECTUS = {"424B3"}
REGISTRATION = {"S-1", "S-1/A", "F-1", "F-1/A", "S-1MEF", "F-1MEF"}
SHELF = {"S-3", "S-3/A", "F-3", "F-3/A", "S-3ASR", "F-3ASR", "S-3MEF"}
FORM_D = {"D", "D/A"}
CURRENT_REPORT = {"8-K", "8-K/A"}
FPI_REPORT = {"6-K", "6-K/A"}
DESPAC = {"S-4", "S-4/A", "F-4", "F-4/A", "425", "PREM14A", "DEFM14A"}

# A 424B2 shelf-takedown issuer filing more than this many in the sweep window is a structured-note
# program (bank notes), not a small-cap financing.
STRUCTURED_NOTE_THRESHOLD = 20

# 8-K items that indicate a financing on their own, and items that need a phrase/party hit to count.
FINANCING_ITEMS_STRONG = {"3.02"}
FINANCING_ITEMS_WITH_PHRASE = {"1.01", "2.03", "3.03", "5.03", "7.01", "8.01"}


def root_form(form: str) -> str:
    return form.split("/")[0]
