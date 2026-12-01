"""Parse EDGAR filing headers.

Two formats are supported:
  * `<accession>.hdr.sgml`: tag-per-line SGML (`<ITEMS>3.02`), the cheapest way to get 8-K item
    numbers for a filing.
  * The text header at the top of `<accession>.txt` / `-index-headers.html`
    (`ITEM INFORMATION:  Unregistered Sales of Equity Securities`), where items are given as
    descriptions and are mapped back to item numbers with ITEM_DESCRIPTIONS.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime

# Form 8-K item numbers and the descriptions EDGAR uses in text headers.
ITEM_DESCRIPTIONS: dict[str, str] = {
    "1.01": "Entry into a Material Definitive Agreement",
    "1.02": "Termination of a Material Definitive Agreement",
    "1.03": "Bankruptcy or Receivership",
    "1.04": "Mine Safety - Reporting of Shutdowns and Patterns of Violations",
    "1.05": "Material Cybersecurity Incidents",
    "2.01": "Completion of Acquisition or Disposition of Assets",
    "2.02": "Results of Operations and Financial Condition",
    "2.03": "Creation of a Direct Financial Obligation or an Obligation under an Off-Balance Sheet Arrangement of a Registrant",
    "2.04": "Triggering Events That Accelerate or Increase a Direct Financial Obligation or an Obligation under an Off-Balance Sheet Arrangement",
    "2.05": "Costs Associated with Exit or Disposal Activities",
    "2.06": "Material Impairments",
    "3.01": "Notice of Delisting or Failure to Satisfy a Continued Listing Rule or Standard; Transfer of Listing",
    "3.02": "Unregistered Sales of Equity Securities",
    "3.03": "Material Modification to Rights of Security Holders",
    "4.01": "Changes in Registrant's Certifying Accountant",
    "4.02": "Non-Reliance on Previously Issued Financial Statements or a Related Audit Report or Completed Interim Review",
    "5.01": "Changes in Control of Registrant",
    "5.02": "Departure of Directors or Certain Officers; Election of Directors; Appointment of Certain Officers; Compensatory Arrangements of Certain Officers",
    "5.03": "Amendments to Articles of Incorporation or Bylaws; Change in Fiscal Year",
    "5.04": "Temporary Suspension of Trading Under Registrant's Employee Benefit Plans",
    "5.05": "Amendments to the Registrant's Code of Ethics, or Waiver of a Provision of the Code of Ethics",
    "5.06": "Change in Shell Company Status",
    "5.07": "Submission of Matters to a Vote of Security Holders",
    "5.08": "Shareholder Director Nominations",
    "6.01": "ABS Informational and Computational Material",
    "6.02": "Change of Servicer or Trustee",
    "6.03": "Change in Credit Enhancement or Other External Support",
    "6.04": "Failure to Make a Required Distribution",
    "6.05": "Securities Act Updating Disclosure",
    "6.06": "Static Pool",
    "7.01": "Regulation FD Disclosure",
    "8.01": "Other Events",
    "9.01": "Financial Statements and Exhibits",
}


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


_DESC_TO_ITEM = {_norm(v): k for k, v in ITEM_DESCRIPTIONS.items()}


def item_from_description(desc: str) -> str | None:
    """Map an EDGAR 'ITEM INFORMATION' description to an item number (prefix match tolerated)."""
    n = _norm(desc)
    if n in _DESC_TO_ITEM:
        return _DESC_TO_ITEM[n]
    for known, item in _DESC_TO_ITEM.items():
        if known.startswith(n) or n.startswith(known):
            return item
    return None


@dataclass
class HeaderEntity:
    role: str  # filer / subject-company / filed-by / reporting-owner / issuer
    cik: int | None = None
    name: str | None = None
    sic: str | None = None
    state_of_incorporation: str | None = None
    business_state: str | None = None
    fiscal_year_end: str | None = None
    file_number: str | None = None


@dataclass
class FilingHeader:
    accession: str | None = None
    form: str | None = None
    filed: date | None = None
    accepted: datetime | None = None
    period: date | None = None
    items: list[str] = field(default_factory=list)
    unmapped_items: list[str] = field(default_factory=list)
    document_count: int | None = None
    entities: list[HeaderEntity] = field(default_factory=list)

    @property
    def primary_filer(self) -> HeaderEntity | None:
        for role in ("filer", "subject-company", "issuer"):
            for e in self.entities:
                if e.role == role:
                    return e
        return self.entities[0] if self.entities else None


def _d(s: str) -> date | None:
    s = s.strip()
    try:
        return datetime.strptime(s[:8], "%Y%m%d").date()
    except ValueError:
        return None


_ROLE_TAGS = {"FILER": "filer", "SUBJECT-COMPANY": "subject-company", "FILED-BY": "filed-by",
              "REPORTING-OWNER": "reporting-owner", "ISSUER": "issuer"}


def parse_sgml_header(text: str) -> FilingHeader:
    h = FilingHeader()
    ent: HeaderEntity | None = None
    block: str | None = None  # BUSINESS-ADDRESS / MAIL-ADDRESS / ...
    for raw in text.splitlines():
        line = raw.strip()
        m = re.match(r"^<(/?)([A-Z0-9-]+)>(.*)$", line)
        if not m:
            continue
        closing, tag, val = m.group(1) == "/", m.group(2), m.group(3).strip()
        if tag in _ROLE_TAGS:
            if closing:
                ent = None
            else:
                ent = HeaderEntity(role=_ROLE_TAGS[tag])
                h.entities.append(ent)
            continue
        if tag in ("BUSINESS-ADDRESS", "MAIL-ADDRESS", "COMPANY-DATA", "FILING-VALUES", "FORMER-COMPANY"):
            block = None if closing else tag
            continue
        if closing:
            continue
        if ent is None:
            if tag == "ACCESSION-NUMBER":
                h.accession = val
            elif tag == "TYPE":
                h.form = val
            elif tag == "FILING-DATE":
                h.filed = _d(val)
            elif tag == "ACCEPTANCE-DATETIME":
                try:
                    h.accepted = datetime.strptime(val[:14], "%Y%m%d%H%M%S")
                except ValueError:
                    pass
            elif tag == "PERIOD":
                h.period = _d(val)
            elif tag == "ITEMS":
                if val and val not in h.items:
                    h.items.append(val)
            elif tag == "PUBLIC-DOCUMENT-COUNT" and val.isdigit():
                h.document_count = int(val)
        else:
            if block == "FORMER-COMPANY":
                continue
            if tag == "CIK" and val.isdigit():
                ent.cik = int(val)
            elif tag == "CONFORMED-NAME":
                ent.name = val
            elif tag == "ASSIGNED-SIC":
                ent.sic = val
            elif tag == "STATE-OF-INCORPORATION":
                ent.state_of_incorporation = val
            elif tag == "FISCAL-YEAR-END":
                ent.fiscal_year_end = val
            elif tag == "FILE-NUMBER":
                ent.file_number = val
            elif tag == "STATE" and block == "BUSINESS-ADDRESS":
                ent.business_state = val
    return h


_TXT_ROLE = {"FILER:": "filer", "SUBJECT COMPANY:": "subject-company", "FILED BY:": "filed-by",
             "REPORTING-OWNER:": "reporting-owner", "ISSUER:": "issuer"}


def parse_text_header(text: str) -> FilingHeader:
    """Parse the plain-text SEC-HEADER at the top of a full submission .txt file."""
    h = FilingHeader()
    ent: HeaderEntity | None = None
    section: str | None = None
    for raw in text.splitlines():
        if raw.startswith("</SEC-HEADER>"):
            break
        line = raw.strip()
        if not line:
            continue
        if line in _TXT_ROLE:
            ent = HeaderEntity(role=_TXT_ROLE[line])
            h.entities.append(ent)
            section = None
            continue
        if line.endswith(":") and ":" not in line[:-1]:
            section = line[:-1]
            continue
        if ":" not in line:
            continue
        key, val = (s.strip() for s in line.split(":", 1))
        if ent is None:
            if key == "ACCESSION NUMBER":
                h.accession = val
            elif key == "CONFORMED SUBMISSION TYPE":
                h.form = val
            elif key == "FILED AS OF DATE":
                h.filed = _d(val)
            elif key == "CONFORMED PERIOD OF REPORT":
                h.period = _d(val)
            elif key == "PUBLIC DOCUMENT COUNT" and val.isdigit():
                h.document_count = int(val)
            elif key == "ITEM INFORMATION":
                item = item_from_description(val)
                if item and item not in h.items:
                    h.items.append(item)
                elif not item:
                    h.unmapped_items.append(val)
        else:
            if section == "FORMER COMPANY":
                continue
            if key == "CENTRAL INDEX KEY" and val.isdigit():
                ent.cik = int(val)
            elif key == "COMPANY CONFORMED NAME":
                ent.name = val
            elif key == "STANDARD INDUSTRIAL CLASSIFICATION":
                m = re.search(r"\[(\d+)\]", val)
                ent.sic = m.group(1) if m else None
            elif key == "STATE OF INCORPORATION":
                ent.state_of_incorporation = val
            elif key == "FISCAL YEAR END":
                ent.fiscal_year_end = val
            elif key == "SEC FILE NUMBER":
                ent.file_number = val
            elif key == "STATE" and section == "BUSINESS ADDRESS":
                ent.business_state = val
    return h
