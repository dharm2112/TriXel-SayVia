"""Phase 4.5 PDF content, multi-page layout, Unicode rendering, and PNG preview verification."""

from __future__ import annotations

from pathlib import Path

import pymupdf

from app.services.prescription_pdf import render_prescription_pdf_bytes

_ARTIFACTS_ROOT = Path(__file__).resolve().parents[2] / "test-artifacts-phase4-5"
_PDF_DIR = _ARTIFACTS_ROOT / "pdfs"
_PREVIEW_DIR = _ARTIFACTS_ROOT / "pdf-previews"


def _sample_snapshot(item_count: int = 1, *, mixed_unicode: bool = False) -> dict[str, object]:
    items = []
    for i in range(1, item_count + 1):
        instr = (
            "દવા જમ્યા પછી લેવી / खाना खाने के बाद लें"
            if mixed_unicode
            else f"Take with water after meals (item {i})"
        )
        items.append(
            {
                "medication_name": f"Demo Medication {i}",
                "formulation": "tablet",
                "strength": "500",
                "strength_unit": "mg",
                "dose": "1",
                "dose_unit": "tablet",
                "route": "oral",
                "frequency": "BD",
                "timing": "after food",
                "duration": "5",
                "duration_unit": "days",
                "quantity": "10",
                "quantity_unit": "tablets",
                "as_needed": False,
                "patient_instructions": instr,
            }
        )
    return {
        "prescription_reference": "SV-RX-45DEMO",
        "version_number": 1,
        "hospital_name": "SayVia Demo Hospital",
        "doctor_name": "Dr. Kavita Shah",
        "department_name": "General Medicine",
        "patient_name": "Aarav Mehta" if not mixed_unicode else "Aarav Mehta (आरव / આરવ)",
        "patient_mrn": "SV-P-100001",
        "patient_dob": "1992-04-15",
        "diagnosis": "Acute upper respiratory infection",
        "patient_instructions": "Drink warm fluids & rest." if not mixed_unicode else "આરામ કરવો / आराम करें",
        "items": items,
    }


def test_phase4_5_pdf_generation_content_multipage_and_previews() -> None:
    _PDF_DIR.mkdir(parents=True, exist_ok=True)
    _PREVIEW_DIR.mkdir(parents=True, exist_ok=True)

    scenarios = [
        ("draft-preview", _sample_snapshot(1), "draft", 1, None, None),
        ("approved-multipage", _sample_snapshot(20), "approved", 1, "2026-12-21T09:00:00+00:00", None),
        ("approved-multilingual", _sample_snapshot(2, mixed_unicode=True), "approved", 2, "2026-12-21T09:05:00+00:00", "Updated instructions"),
        ("cancelled-rx", _sample_snapshot(1), "cancelled", 1, "2026-12-21T09:00:00+00:00", None),
        ("superseded-v1", _sample_snapshot(1), "superseded", 1, "2026-12-21T09:00:00+00:00", None),
    ]

    for slug, snap, status, ver, approved_at, amend_reason in scenarios:
        pdf_bytes = render_prescription_pdf_bytes(
            snapshot=snap,
            status=status,
            version_number=ver,
            approved_at_iso=approved_at,
            cancellation_reason="Patient switched therapy" if status == "cancelled" else None,
            amendment_reason=amend_reason,
            is_production_issued=False,
        )
        assert pdf_bytes.startswith(b"%PDF")
        pdf_path = _PDF_DIR / f"{slug}.pdf"
        pdf_path.write_bytes(pdf_bytes)

        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        assert len(doc) >= 1
        # Verify A4 dimensions (595 x 842 pt)
        rect = doc[0].rect
        assert 590 <= rect.width <= 600
        assert 838 <= rect.height <= 846

        full_text = "\n".join(page.get_text() for page in doc)
        assert "SV-RX-45DEMO" in full_text
        assert "DEMO / DEVELOPMENT DOCUMENT" in full_text
        if status == "draft":
            assert "DRAFT - NOT APPROVED" in full_text
        if status == "cancelled":
            assert "CANCELLED" in full_text
        if status == "superseded":
            assert "SUPERSEDED" in full_text
        if slug == "approved-multipage":
            assert len(doc) >= 2
            assert "Medication" in doc[1].get_text()  # repeated table header

        for idx, page in enumerate(doc, start=1):
            pix = page.get_pixmap(dpi=130)
            pix.save(str(_PREVIEW_DIR / f"{slug}-p{idx}.png"))
        doc.close()
