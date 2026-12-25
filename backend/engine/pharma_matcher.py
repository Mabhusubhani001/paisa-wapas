"""Strict 6-attribute Jan Aushadhi generic medicine unit-price matcher."""

from datetime import date
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import re

from backend.db.catalog import JanAushadhiEntry
from backend.engine.money import paise_to_rupees_str
from backend.engine.regulatory import resolve_regulatory_reference
from backend.privacy.redactor import sanitize_text_for_storage
from backend.schemas.audit import (
    AuditFinding,
    DeterministicCalculation,
    RegulatoryReference,
)
from backend.schemas.common import Provenance, VerificationStatus
from backend.schemas.extraction import ExtractedDocument, InvoiceLineItem, PharmaAttributes

PHARMA_RULE_VERSION = "pharma_match_v1.0"
MANDATORY_PHARMA_DISCLAIMER = (
    "Informational price comparison only — never alter, substitute, or stop prescribed "
    "medication on your own. Always consult your prescribing doctor or a licensed pharmacist."
)

_SPACE_RE = re.compile(r"\s+")
_SALT_SPLIT_RE = re.compile(r"\s*(?:\+|/|&|,|\band\b)\s*", re.IGNORECASE)
_MEDICINE_NAME_RE = re.compile(
    r"\b(?:tab|tabs|tablet|tablets|cap|caps|capsule|capsules|syp|syrup|inj|injection|oint|ointment|drop|drops|mg|mcg|ml|gel|cream|strip)\b",
    re.IGNORECASE,
)

_DOSAGE_ALIASES = {
    "tab": "tablet",
    "tabs": "tablet",
    "tablet": "tablet",
    "tablets": "tablet",
    "cap": "capsule",
    "caps": "capsule",
    "capsule": "capsule",
    "capsules": "capsule",
    "syp": "syrup",
    "syrup": "syrup",
    "inj": "injection",
    "injection": "injection",
    "oint": "ointment",
    "ointment": "ointment",
    "drop": "drops",
    "drops": "drops",
}

_FORMULATION_ALIASES = {
    "ir": "IR",
    "immediate release": "IR",
    "immediate-release": "IR",
    "plain": "IR",
    "standard": "IR",
    "sr": "SR",
    "sustained release": "SR",
    "sustained-release": "SR",
    "er": "ER",
    "extended release": "ER",
    "extended-release": "ER",
    "xr": "XR",
    "cr": "CR",
    "controlled release": "CR",
    "ec": "EC",
    "enteric coated": "EC",
    "enteric-coated": "EC",
    "gastro-resistant": "EC",
    "gastro resistant": "EC",
    "dr": "DR",
    "dt": "DT",
    "dispersible": "DT",
}


def _normalize_ingredients(raw: str) -> tuple[str, ...]:
    parts = [
        _SPACE_RE.sub(" ", part.strip().lower())
        for part in _SALT_SPLIT_RE.split(raw)
        if part.strip()
    ]
    return tuple(sorted(parts))


def _normalize_strength(raw: str) -> str:
    return _SPACE_RE.sub("", raw.strip().lower())


def _normalize_dosage_form(raw: str) -> str:
    key = _SPACE_RE.sub(" ", raw.strip().lower())
    return _DOSAGE_ALIASES.get(key, key)


def _normalize_formulation_type(raw: str) -> str:
    key = _SPACE_RE.sub(" ", raw.strip().lower())
    return _FORMULATION_ALIASES.get(key, raw.strip().upper())


def _missing_pharma_fields(attrs: PharmaAttributes, item: InvoiceLineItem) -> list[str]:
    missing: list[str] = []
    if not (attrs.active_ingredient and attrs.active_ingredient.strip()):
        missing.append("active_ingredient")
    if not (attrs.strength and attrs.strength.strip()):
        missing.append("strength")
    if not (attrs.dosage_form and attrs.dosage_form.strip()):
        missing.append("dosage_form")
    if not (attrs.formulation_type and attrs.formulation_type.strip()):
        missing.append("formulation_type")
    if attrs.pack_size is None or attrs.pack_size <= 0:
        missing.append("pack_size")

    has_pack_price = (item.unit_price_paise is not None and item.unit_price_paise > 0) or (
        item.line_total_paise is not None
        and item.line_total_paise > 0
        and item.quantity is not None
        and item.quantity > 0
    )
    if not has_pack_price:
        missing.append("unit_price")
    return missing


def _compute_billed_unit_and_total_units(
    item: InvoiceLineItem, pack_size: int
) -> tuple[int, Decimal]:
    qty = item.quantity if (item.quantity is not None and item.quantity > 0) else Decimal(1)
    total_units = qty * Decimal(pack_size)
    if item.line_total_paise is not None and item.line_total_paise > 0:
        billed_unit = int(
            (Decimal(item.line_total_paise) / total_units).quantize(
                Decimal("1"), rounding=ROUND_HALF_UP
            )
        )
        return billed_unit, total_units

    assert item.unit_price_paise is not None
    billed_unit = int(
        (Decimal(item.unit_price_paise) / Decimal(pack_size)).quantize(
            Decimal("1"), rounding=ROUND_HALF_UP
        )
    )
    return billed_unit, total_units


def _has_medicine_signal(attrs: PharmaAttributes, item_name: str) -> bool:
    """Return True if at least one extracted pharma attribute or medicine keyword exists."""
    has_attr = any(
        [
            bool(attrs.active_ingredient and attrs.active_ingredient.strip()),
            bool(attrs.strength and attrs.strength.strip()),
            bool(attrs.dosage_form and attrs.dosage_form.strip()),
            bool(attrs.formulation_type and attrs.formulation_type.strip()),
            attrs.pack_size is not None and attrs.pack_size > 0,
        ]
    )
    return has_attr or bool(_MEDICINE_NAME_RE.search(item_name))


def _stable_id(prefix: str, key: str) -> str:
    return f"{prefix}-{hashlib.sha256(key.encode('utf-8')).hexdigest()[:10]}"


def match_pharmacy_medicines(
    doc: ExtractedDocument,
    catalog: list[JanAushadhiEntry],
) -> list[AuditFinding]:
    """Compare billed medicines against Jan Aushadhi catalog under strict 6-attribute safety."""
    if doc.extraction_status == "failed" or not doc.line_items:
        return []

    findings: list[AuditFinding] = []
    is_partial = doc.extraction_status == "partial"

    for idx, item in enumerate(doc.line_items):
        attrs = item.pharma_attributes
        if attrs is None or not _has_medicine_signal(attrs, item.item_name):
            continue

        clean_name = sanitize_text_for_storage(item.item_name)
        evidence = [
            Provenance(
                page_no=item.provenance.page_no,
                row_index=item.provenance.row_index,
                raw_text_redacted=sanitize_text_for_storage(item.provenance.raw_text_redacted),
            )
        ]

        missing = _missing_pharma_fields(attrs, item)
        if missing:
            findings.append(
                AuditFinding(
                    finding_id=_stable_id("pharma-inc", f"{idx}|{clean_name}"),
                    category="pharma_comparison",
                    title=f"Generic comparison unavailable (incomplete label): {clean_name}",
                    verification_status="unverified",
                    observed_evidence=evidence,
                    extraction_status=doc.extraction_status,
                    deterministic_calc=DeterministicCalculation(
                        rule_id="pharma_6attr_guardrail",
                        rule_version=PHARMA_RULE_VERSION,
                        inputs={"item_name": clean_name, "missing_attributes": missing},
                        one_time_observed_paise=None,
                        recurring_cycle_paise=None,
                        annualised_estimate_paise=None,
                        illustrative_sip_10yr_paise=None,
                        sip_assumption_note=None,
                        explanation=(
                            f"Cannot safely match '{clean_name}' against generic reference prices because "
                            f"the bill omits required attribute(s): {', '.join(missing)}. No savings claimed."
                        ),
                    ),
                    prism_triage=None,
                    guidance_draft=None,
                    regulatory_basis=RegulatoryReference(
                        source_key=None,
                        verification_status="not_applicable",
                        summary="Requires all 6 equivalence attributes before showing a price comparison.",
                        effective_date=None,
                    ),
                    assumptions_and_limitations=[
                        MANDATORY_PHARMA_DISCLAIMER,
                        "Strict 6-attribute safety gate blocked comparison due to missing bill details.",
                    ],
                )
            )
            continue

        assert attrs.active_ingredient is not None
        assert attrs.strength is not None
        assert attrs.dosage_form is not None
        assert attrs.formulation_type is not None
        assert attrs.pack_size is not None

        req_ing = _normalize_ingredients(attrs.active_ingredient)
        req_str = _normalize_strength(attrs.strength)
        req_form = _normalize_dosage_form(attrs.dosage_form)
        req_rel = _normalize_formulation_type(attrs.formulation_type)
        req_pack = attrs.pack_size

        matched = next(
            (
                entry
                for entry in catalog
                if _normalize_ingredients(entry.active_ingredient) == req_ing
                and _normalize_strength(entry.strength) == req_str
                and _normalize_dosage_form(entry.dosage_form) == req_form
                and _normalize_formulation_type(entry.formulation_type) == req_rel
                and entry.pack_size == req_pack
            ),
            None,
        )
        if matched is None:
            continue

        billed_unit_paise, total_units = _compute_billed_unit_and_total_units(item, req_pack)
        if billed_unit_paise <= matched.unit_price_paise:
            continue

        unit_diff = billed_unit_paise - matched.unit_price_paise
        total_diff_paise = int(
            (Decimal(unit_diff) * total_units).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        )
        status: VerificationStatus = "unverified" if is_partial else "probable"

        verified_date = date.fromisoformat(matched.last_verified_at)
        reg_ref = resolve_regulatory_reference("pmbjp_jan_aushadhi", transaction_date=verified_date)
        assumptions = [
            MANDATORY_PHARMA_DISCLAIMER,
            "Potential unit-price comparison only — not a guaranteed saving (stock and prescriber suitability vary).",
            f"Reference catalog source: {matched.source_url} (last verified {matched.last_verified_at}).",
        ]
        if is_partial:
            assumptions.append("Document extraction status was 'partial'; capped at 'unverified'.")

        findings.append(
            AuditFinding(
                finding_id=_stable_id(
                    "pharma-cmp",
                    f"{idx}|{clean_name}|{matched.active_ingredient}|{matched.strength}",
                ),
                category="pharma_comparison",
                title=(
                    f"Unit-price comparison: {clean_name} vs. Jan Aushadhi "
                    f"{matched.active_ingredient} {matched.strength}"
                ),
                verification_status=status,
                observed_evidence=evidence,
                extraction_status=doc.extraction_status,
                deterministic_calc=DeterministicCalculation(
                    rule_id="pharma_6attr_unit_comparison",
                    rule_version=PHARMA_RULE_VERSION,
                    inputs={
                        "item_name": clean_name,
                        "active_ingredient": matched.active_ingredient,
                        "strength": matched.strength,
                        "dosage_form": matched.dosage_form,
                        "formulation_type": matched.formulation_type,
                        "pack_size": matched.pack_size,
                        "total_units": str(total_units),
                        "billed_unit_paise": billed_unit_paise,
                        "reference_unit_paise": matched.unit_price_paise,
                        "reference_pack_mrp_paise": matched.pack_mrp_paise,
                    },
                    one_time_observed_paise=total_diff_paise,
                    recurring_cycle_paise=None,
                    annualised_estimate_paise=None,
                    illustrative_sip_10yr_paise=None,
                    sip_assumption_note=None,
                    explanation=(
                        f"Matched all 6 attributes ({matched.active_ingredient} {matched.strength} "
                        f"{matched.dosage_form}, {matched.formulation_type}, pack of {matched.pack_size}): "
                        f"billed ~{paise_to_rupees_str(billed_unit_paise)}/unit vs. Jan Aushadhi reference "
                        f"{paise_to_rupees_str(matched.unit_price_paise)}/unit "
                        f"(potential difference {paise_to_rupees_str(total_diff_paise)} across {total_units} units)."
                    ),
                ),
                prism_triage=None,
                guidance_draft=None,
                regulatory_basis=reg_ref,
                assumptions_and_limitations=assumptions,
            )
        )

    return findings
