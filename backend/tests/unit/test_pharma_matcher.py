"""Unit tests for strict 6-attribute Jan Aushadhi medicine matcher and safety guards."""

from decimal import Decimal

from backend.db.catalog import load_seed_entries, seed_jan_aushadhi_catalog
from backend.db.sqlite import init_db
from backend.engine.pharma_matcher import (
    MANDATORY_PHARMA_DISCLAIMER,
    PHARMA_RULE_VERSION,
    match_pharmacy_medicines,
)
from backend.schemas.common import Provenance
from backend.schemas.extraction import ExtractedDocument, InvoiceLineItem, PharmaAttributes


def _med_item(
    name: str,
    *,
    qty: str = "1",
    unit_price_paise: int | None = 3400,
    line_total_paise: int | None = 3400,
    active_ingredient: str | None = "Paracetamol",
    strength: str | None = "650mg",
    dosage_form: str | None = "tablet",
    formulation_type: str | None = "IR",
    pack_size: int | None = 15,
) -> InvoiceLineItem:
    return InvoiceLineItem(
        item_name=name,
        quantity=Decimal(qty),
        unit_price_paise=unit_price_paise,
        line_total_paise=line_total_paise,
        pharma_attributes=PharmaAttributes(
            active_ingredient=active_ingredient,
            strength=strength,
            dosage_form=dosage_form,
            formulation_type=formulation_type,
            pack_size=pack_size,
        ),
        provenance=Provenance(page_no=1, row_index=0, raw_text_redacted=name),
    )


def test_valid_6_attribute_match_computes_exact_unit_difference():
    catalog = load_seed_entries()
    # Dolo 650 strip of 15 tablets billed at Rs 34.00 -> 227 paise/unit vs 100 paise/unit reference
    # (227 - 100) * 15 = 1905 paise potential unit-price difference
    doc = ExtractedDocument(
        doc_type="pharmacy_bill",
        extraction_status="validated",
        line_items=[
            _med_item(
                "Dolo 650 Tablet (15s)",
                qty="1",
                unit_price_paise=3400,
                line_total_paise=3400,
                active_ingredient="Paracetamol",
                strength="650 mg",
                dosage_form="Tabs",
                formulation_type="Immediate Release",
                pack_size=15,
            )
        ],
    )
    findings = match_pharmacy_medicines(doc, catalog)
    assert len(findings) == 1
    f = findings[0]
    assert f.category == "pharma_comparison"
    assert f.verification_status == "probable"
    assert f.deterministic_calc.rule_version == PHARMA_RULE_VERSION
    assert f.deterministic_calc.inputs["billed_unit_paise"] == 227
    assert f.deterministic_calc.inputs["reference_unit_paise"] == 100
    assert f.deterministic_calc.one_time_observed_paise == 1905
    assert MANDATORY_PHARMA_DISCLAIMER in f.assumptions_and_limitations


def test_safety_rejections_for_fdc_strength_release_form_and_pack_mismatch():
    catalog = load_seed_entries()
    doc = ExtractedDocument(
        doc_type="pharmacy_bill",
        extraction_status="validated",
        line_items=[
            # 1. Single-salt vs FDC mismatch (Paracetamol + Caffeine must NEVER match Paracetamol alone)
            _med_item("Brand Cold FDC", active_ingredient="Paracetamol + Caffeine", strength="500mg", pack_size=10),
            # 2. Strength mismatch (650mg vs 500mg catalog entry when pack=10)
            _med_item("Brand Para 650 (10s)", active_ingredient="Paracetamol", strength="650mg", pack_size=10),
            # 3. Release profile mismatch (SR vs IR Metformin 500mg)
            _med_item("Glycomet SR 500", active_ingredient="Metformin", strength="500mg", formulation_type="SR", pack_size=10),
            # 4. Dosage form mismatch (capsule vs tablet)
            _med_item("Brand Panto Cap", active_ingredient="Pantoprazole", strength="40mg", dosage_form="capsule", formulation_type="EC", pack_size=10),
            # 5. Pack size mismatch (15s vs 10s Telmisartan)
            _med_item("Telma 40 (15s)", active_ingredient="Telmisartan", strength="40mg", pack_size=15),
        ],
    )
    assert match_pharmacy_medicines(doc, catalog) == []


def test_incomplete_bill_guardrail_and_partial_extraction_cap():
    catalog = load_seed_entries()
    incomplete_doc = ExtractedDocument(
        doc_type="pharmacy_bill",
        extraction_status="validated",
        line_items=[
            _med_item(
                "Unknown Brand Strip",
                active_ingredient="Metformin",
                strength=None,
                formulation_type=None,
                pack_size=None,
            )
        ],
    )
    inc_findings = match_pharmacy_medicines(incomplete_doc, catalog)
    assert len(inc_findings) == 1
    assert inc_findings[0].verification_status == "unverified"
    assert inc_findings[0].deterministic_calc.one_time_observed_paise is None
    assert MANDATORY_PHARMA_DISCLAIMER in inc_findings[0].assumptions_and_limitations

    partial_doc = ExtractedDocument(
        doc_type="pharmacy_bill",
        extraction_status="partial",
        line_items=[_med_item("Dolo 650", line_total_paise=3400)],
    )
    partial_findings = match_pharmacy_medicines(partial_doc, catalog)
    assert len(partial_findings) == 1
    assert partial_findings[0].verification_status == "unverified"


async def test_catalog_seed_is_idempotent(tmp_path):
    db_file = str(tmp_path / "catalog.db")
    await init_db(db_file)
    inserted_first = await seed_jan_aushadhi_catalog(db_file)
    inserted_second = await seed_jan_aushadhi_catalog(db_file)
    assert inserted_first == 8
    assert inserted_second == 0


def test_non_medicine_item_with_no_pharma_signal_is_skipped():
    catalog = load_seed_entries()
    doc = ExtractedDocument(
        doc_type="pharmacy_bill",
        extraction_status="validated",
        line_items=[
            _med_item(
                "SWEAT SHIRT XS PET WAYS",
                active_ingredient=None,
                strength=None,
                dosage_form=None,
                formulation_type=None,
                pack_size=None,
            ),
            _med_item(
                "Tixylix syp",
                active_ingredient=None,
                strength=None,
                dosage_form=None,
                formulation_type=None,
                pack_size=None,
            ),
        ],
    )
    findings = match_pharmacy_medicines(doc, catalog)
    assert len(findings) == 1
    assert "Tixylix syp" in findings[0].title
