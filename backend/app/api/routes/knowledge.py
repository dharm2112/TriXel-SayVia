from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.dependencies import StaffContext, require_permission
from app.db import get_db
from app.models import KnowledgeDocument
from app.schemas import (
    KnowledgeDocumentApproveRequest,
    KnowledgeDocumentCreateRequest,
    KnowledgeDocumentResponse,
    WebsiteImportRequest,
    WebsiteImportResponse,
)
from app.services.knowledge import (
    KnowledgeDocumentNotFound,
    KnowledgeInvalidStateError,
    approve_document,
    create_draft_document,
    revoke_document,
)
from app.services.website_collector import (
    WebsiteAccessRestrictedError,
    WebsiteFetchError,
    WebsiteValidationError,
    import_website_to_knowledge_drafts,
)

router = APIRouter(prefix="/staff/knowledge-documents", tags=["knowledge"])


@router.get("", response_model=list[KnowledgeDocumentResponse])
def list_knowledge_documents(
    context: StaffContext = Depends(require_permission("hospital:settings:manage")),
    db: Session = Depends(get_db),
) -> list[KnowledgeDocument]:
    return list(
        db.scalars(
            select(KnowledgeDocument)
            .where(KnowledgeDocument.hospital_id == context.hospital.hospital_id)
            .order_by(KnowledgeDocument.created_at.desc())
        ).all()
    )


@router.post("", response_model=KnowledgeDocumentResponse, status_code=201)
def create_knowledge_document_draft(
    payload: KnowledgeDocumentCreateRequest,
    context: StaffContext = Depends(require_permission("hospital:settings:manage")),
    db: Session = Depends(get_db),
) -> KnowledgeDocument:
    try:
        return create_draft_document(
            db,
            hospital_id=context.hospital.hospital_id,
            actor_user_id=context.user.user_id,
            title=payload.title,
            locale=payload.locale,
            source_label=payload.source_label,
            raw_text=payload.raw_text,
            effective_from=payload.effective_from,
            effective_to=payload.effective_to,
        )
    except KnowledgeInvalidStateError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "INVALID_KNOWLEDGE_DATES", "message": str(exc)},
        ) from exc


@router.post("/{document_id}/approve", response_model=KnowledgeDocumentResponse)
def approve_knowledge_document(
    document_id: UUID,
    payload: KnowledgeDocumentApproveRequest | None = None,
    context: StaffContext = Depends(require_permission("hospital:settings:manage")),
    db: Session = Depends(get_db),
) -> KnowledgeDocument:
    try:
        return approve_document(
            db,
            hospital_id=context.hospital.hospital_id,
            document_id=document_id,
            actor_user_id=context.user.user_id,
            effective_from=payload.effective_from if payload else None,
            effective_to=payload.effective_to if payload else None,
        )
    except KnowledgeDocumentNotFound as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "KNOWLEDGE_DOCUMENT_NOT_FOUND", "message": "Knowledge document not found."},
        ) from exc
    except KnowledgeInvalidStateError as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": "INVALID_KNOWLEDGE_STATE", "message": str(exc)},
        ) from exc


@router.post("/{document_id}/revoke", response_model=KnowledgeDocumentResponse)
def revoke_knowledge_document(
    document_id: UUID,
    context: StaffContext = Depends(require_permission("hospital:settings:manage")),
    db: Session = Depends(get_db),
) -> KnowledgeDocument:
    try:
        return revoke_document(
            db,
            hospital_id=context.hospital.hospital_id,
            document_id=document_id,
            actor_user_id=context.user.user_id,
        )
    except KnowledgeDocumentNotFound as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "KNOWLEDGE_DOCUMENT_NOT_FOUND", "message": "Knowledge document not found."},
        ) from exc


@router.post("/import-website", response_model=WebsiteImportResponse, status_code=201)
def import_website_knowledge_drafts(
    payload: WebsiteImportRequest,
    context: StaffContext = Depends(require_permission("hospital:settings:manage")),
    db: Session = Depends(get_db),
) -> WebsiteImportResponse:
    try:
        result = import_website_to_knowledge_drafts(
            db,
            hospital_id=context.hospital.hospital_id,
            actor_user_id=context.user.user_id,
            url=payload.url,
            locale=payload.locale,
        )
    except WebsiteValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "WEBSITE_VALIDATION_ERROR", "message": str(exc)},
        ) from exc
    except WebsiteAccessRestrictedError as exc:
        raise HTTPException(
            status_code=403,
            detail={"code": "WEBSITE_ACCESS_RESTRICTED", "message": str(exc)},
        ) from exc
    except WebsiteFetchError as exc:
        raise HTTPException(
            status_code=502,
            detail={"code": "WEBSITE_FETCH_ERROR", "message": str(exc)},
        ) from exc

    return WebsiteImportResponse(
        source_url=result.source_url,
        collected_at=result.collected_at,
        created_count=len(result.created_documents),
        skipped_duplicates=result.skipped_duplicates,
        documents=[KnowledgeDocumentResponse.model_validate(doc) for doc in result.created_documents],
    )
