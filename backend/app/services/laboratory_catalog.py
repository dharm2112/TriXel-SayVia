"""Phase 8.3 diagnostic service catalog, departments, panels, and concurrency-safe reference sequences."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models.billing import ServiceCatalog
from app.models.laboratory import (
    DiagnosticService,
    LaboratoryDepartment,
    LaboratoryPanelItem,
    LaboratorySequence,
)
from app.services.audit import record_audit_event


def next_lab_ref(db: Session, hospital_id: UUID, seq_key: str, prefix: str) -> str:
    year = datetime.now(timezone.utc).year
    seq = db.scalar(
        select(LaboratorySequence)
        .where(
            LaboratorySequence.hospital_id == hospital_id,
            LaboratorySequence.seq_key == seq_key,
            LaboratorySequence.seq_year == year,
        )
        .with_for_update()
    )
    if seq is None:
        from sqlalchemy.exc import IntegrityError

        try:
            with db.begin_nested():
                seq = LaboratorySequence(hospital_id=hospital_id, seq_key=seq_key, seq_year=year, last_value=0)
                db.add(seq)
                db.flush()
        except IntegrityError:
            pass
        seq = db.scalar(
            select(LaboratorySequence)
            .where(
                LaboratorySequence.hospital_id == hospital_id,
                LaboratorySequence.seq_key == seq_key,
                LaboratorySequence.seq_year == year,
            )
            .with_for_update()
        )
        assert seq is not None
    seq.last_value += 1
    db.flush()
    return f"{prefix}-{year}-{seq.last_value:06d}"


def create_lab_department(
    db: Session,
    *,
    hospital_id: UUID,
    code: str,
    name: str,
    description: str = "",
    actor_user_id: UUID | None = None,
) -> LaboratoryDepartment:
    clean_code = code.strip().upper()
    existing = db.scalar(
        select(LaboratoryDepartment).where(LaboratoryDepartment.hospital_id == hospital_id, LaboratoryDepartment.code == clean_code)
    )
    if existing is not None:
        raise HTTPException(status_code=409, detail={"code": "LAB_DEPT_EXISTS", "message": f"Department '{clean_code}' already exists."})
    dept = LaboratoryDepartment(
        hospital_id=hospital_id,
        code=clean_code,
        name=name.strip(),
        description=description.strip(),
        is_active=True,
    )
    db.add(dept)
    db.flush()
    record_audit_event(
        db,
        "laboratory.department.created",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="lab_department",
        target_id=dept.lab_department_id,
        details={"code": clean_code},
        commit=False,
    )
    db.commit()
    db.refresh(dept)
    return dept


def list_lab_departments(db: Session, *, hospital_id: UUID, active_only: bool = True) -> list[LaboratoryDepartment]:
    stmt = select(LaboratoryDepartment).where(LaboratoryDepartment.hospital_id == hospital_id)
    if active_only:
        stmt = stmt.where(LaboratoryDepartment.is_active.is_(True))
    return list(db.scalars(stmt.order_by(LaboratoryDepartment.name.asc())).all())


def create_diagnostic_service(
    db: Session,
    *,
    hospital_id: UUID,
    code: str,
    display_name: str,
    category: str = "general_pathology",
    lab_department_id: UUID | None = None,
    billing_service_id: UUID | None = None,
    aliases: list[str] | None = None,
    description: str = "",
    is_panel: bool = False,
    requires_specimen: bool = True,
    requires_appointment: bool = False,
    turnaround_minutes: int = 120,
    result_format: str = "structured",
    patient_instructions: str | None = None,
    reference_schema: list[dict[str, object]] | None = None,
    component_service_ids: list[UUID] | None = None,
    actor_user_id: UUID | None = None,
) -> DiagnosticService:
    clean_code = code.strip().upper()
    existing = db.scalar(
        select(DiagnosticService).where(DiagnosticService.hospital_id == hospital_id, DiagnosticService.code == clean_code)
    )
    if existing is not None:
        raise HTTPException(status_code=409, detail={"code": "LAB_SERVICE_EXISTS", "message": f"Diagnostic service '{clean_code}' already exists."})

    if lab_department_id is not None:
        dept = db.get(LaboratoryDepartment, lab_department_id)
        if dept is None or dept.hospital_id != hospital_id:
            raise HTTPException(status_code=404, detail={"code": "LAB_DEPT_NOT_FOUND", "message": "Laboratory department not found."})

    if billing_service_id is not None:
        bsvc = db.get(ServiceCatalog, billing_service_id)
        if bsvc is None or bsvc.hospital_id != hospital_id:
            raise HTTPException(status_code=404, detail={"code": "BILLING_SERVICE_NOT_FOUND", "message": "Billing service not found."})

    svc = DiagnosticService(
        hospital_id=hospital_id,
        lab_department_id=lab_department_id,
        billing_service_id=billing_service_id,
        code=clean_code,
        display_name=display_name.strip(),
        aliases_json=[a.strip() for a in (aliases or []) if a.strip()],
        category=category,
        description=description.strip(),
        is_panel=is_panel,
        requires_specimen=requires_specimen,
        requires_appointment=requires_appointment,
        turnaround_minutes=max(1, int(turnaround_minutes)),
        result_format=result_format,
        patient_instructions=patient_instructions.strip() if patient_instructions else None,
        reference_schema_json=list(reference_schema or []),
        catalog_version=1,
        is_active=True,
        created_by_user_id=actor_user_id,
    )
    db.add(svc)
    db.flush()

    if is_panel and component_service_ids:
        for idx, cid in enumerate(component_service_ids):
            comp = db.get(DiagnosticService, cid)
            if comp is None or comp.hospital_id != hospital_id or comp.service_id == svc.service_id:
                raise HTTPException(status_code=422, detail={"code": "INVALID_PANEL_COMPONENT", "message": "Invalid panel component service."})
            db.add(
                LaboratoryPanelItem(
                    hospital_id=hospital_id,
                    panel_service_id=svc.service_id,
                    component_service_id=comp.service_id,
                    sort_order=idx,
                )
            )

    record_audit_event(
        db,
        "laboratory.catalog.created",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="lab_diagnostic_service",
        target_id=svc.service_id,
        details={"code": clean_code, "is_panel": is_panel},
        commit=False,
    )
    db.commit()
    db.refresh(svc)
    return svc


def update_diagnostic_service(
    db: Session,
    *,
    hospital_id: UUID,
    service_id: UUID,
    display_name: str | None = None,
    description: str | None = None,
    turnaround_minutes: int | None = None,
    billing_service_id: UUID | None = None,
    patient_instructions: str | None = None,
    reference_schema: list[dict[str, object]] | None = None,
    is_active: bool | None = None,
    actor_user_id: UUID | None = None,
) -> DiagnosticService:
    svc = db.scalar(
        select(DiagnosticService).where(DiagnosticService.hospital_id == hospital_id, DiagnosticService.service_id == service_id).with_for_update()
    )
    if svc is None:
        raise HTTPException(status_code=404, detail={"code": "LAB_SERVICE_NOT_FOUND", "message": "Diagnostic service not found."})

    if display_name is not None:
        svc.display_name = display_name.strip()
    if description is not None:
        svc.description = description.strip()
    if turnaround_minutes is not None:
        svc.turnaround_minutes = max(1, int(turnaround_minutes))
    if billing_service_id is not None:
        bsvc = db.get(ServiceCatalog, billing_service_id)
        if bsvc is None or bsvc.hospital_id != hospital_id:
            raise HTTPException(status_code=404, detail={"code": "BILLING_SERVICE_NOT_FOUND", "message": "Billing service not found."})
        svc.billing_service_id = billing_service_id
    if patient_instructions is not None:
        svc.patient_instructions = patient_instructions.strip()
    if reference_schema is not None:
        svc.reference_schema_json = list(reference_schema)
    if is_active is not None:
        svc.is_active = bool(is_active)

    svc.catalog_version += 1
    record_audit_event(
        db,
        "laboratory.catalog.updated",
        "success",
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        target_type="lab_diagnostic_service",
        target_id=svc.service_id,
        details={"catalog_version": svc.catalog_version},
        commit=False,
    )
    db.commit()
    db.refresh(svc)
    return svc


def list_diagnostic_services(
    db: Session,
    *,
    hospital_id: UUID,
    q: str | None = None,
    category: str | None = None,
    active_only: bool = True,
) -> list[DiagnosticService]:
    stmt = select(DiagnosticService).where(DiagnosticService.hospital_id == hospital_id)
    if active_only:
        stmt = stmt.where(DiagnosticService.is_active.is_(True))
    if category:
        stmt = stmt.where(DiagnosticService.category == category)
    if q and q.strip():
        pat = f"%{q.strip()}%"
        stmt = stmt.where(or_(DiagnosticService.display_name.ilike(pat), DiagnosticService.code.ilike(pat), DiagnosticService.description.ilike(pat)))
    rows = list(db.scalars(stmt.order_by(DiagnosticService.display_name.asc())).all())
    if q and q.strip() and not rows:
        # Also check JSON aliases in Python cleanly
        ql = q.strip().lower()
        all_rows = db.scalars(select(DiagnosticService).where(DiagnosticService.hospital_id == hospital_id, DiagnosticService.is_active.is_(True))).all()
        rows = [s for s in all_rows if any(ql in a.lower() for a in (s.aliases_json or []))]
    return rows


def get_panel_component_ids(db: Session, *, hospital_id: UUID, panel_service_id: UUID) -> list[UUID]:
    items = db.scalars(
        select(LaboratoryPanelItem)
        .where(LaboratoryPanelItem.hospital_id == hospital_id, LaboratoryPanelItem.panel_service_id == panel_service_id)
        .order_by(LaboratoryPanelItem.sort_order.asc())
    ).all()
    return [i.component_service_id for i in items]
