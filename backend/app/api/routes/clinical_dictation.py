"""Authenticated doctor-only voice dictation API routes."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.routes.voice import get_speech_provider
from app.auth.dependencies import DoctorContext, require_doctor_context
from app.config import Settings, get_settings
from app.db import get_db
from app.schemas import AssistantLanguage
from app.services.clinical_dictation import (
    apply_dictation_draft,
    extract_dictation_draft,
    transcribe_doctor_audio,
)
from app.services.speech import SpeechProvider

router = APIRouter(prefix="/doctor/encounters", tags=["clinical-dictation"])


class DictationExtractRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmed_transcript: str = Field(..., min_length=1, max_length=10000)
    locale: AssistantLanguage = AssistantLanguage.ENGLISH_INDIA
    dictation_id: UUID | None = None


class DictationApplyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    accepted_fields: list[str] = Field(default_factory=list)
    create_prescription_draft: bool = True


@router.post("/{encounter_id}/dictation/transcribe")
async def doctor_dictation_transcribe(
    encounter_id: UUID,
    request: Request,
    response: Response,
    language: AssistantLanguage = AssistantLanguage.ENGLISH_INDIA,
    doctor_ctx: DoctorContext = Depends(require_doctor_context("clinical:write")),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    speech: SpeechProvider = Depends(get_speech_provider),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    content_type = request.headers.get("content-type", "").split(";", maxsplit=1)[0].lower()
    if content_type not in {"audio/wav", "audio/x-wav"}:
        raise HTTPException(
            status_code=415,
            detail={"code": "UNSUPPORTED_AUDIO_FORMAT", "message": "Send a WAV audio recording."},
        )
    content_length = request.headers.get("content-length")
    if content_length is not None and content_length.isdigit() and int(content_length) > settings.clinical_max_audio_bytes:
        raise HTTPException(
            status_code=413,
            detail={"code": "AUDIO_TOO_LARGE", "message": "Clinical recording exceeds maximum allowed size."},
        )
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > settings.clinical_max_audio_bytes:
            raise HTTPException(
                status_code=413,
                detail={"code": "AUDIO_TOO_LARGE", "message": "Clinical recording exceeds maximum allowed size."},
            )
        chunks.append(chunk)
    audio_bytes = b"".join(chunks)

    return await transcribe_doctor_audio(
        db,
        settings=settings,
        speech=speech,
        hospital_id=doctor_ctx.staff.hospital.hospital_id,
        encounter_id=encounter_id,
        doctor_id=doctor_ctx.doctor.doctor_id,
        actor_user_id=doctor_ctx.staff.user.user_id,
        audio_bytes=audio_bytes,
        locale=language,
    )


@router.post("/{encounter_id}/dictation/extract")
def doctor_dictation_extract(
    encounter_id: UUID,
    payload: DictationExtractRequest,
    response: Response,
    doctor_ctx: DoctorContext = Depends(require_doctor_context("clinical:write")),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return extract_dictation_draft(
        db,
        settings=settings,
        hospital_id=doctor_ctx.staff.hospital.hospital_id,
        encounter_id=encounter_id,
        dictation_id=payload.dictation_id,
        doctor_id=doctor_ctx.doctor.doctor_id,
        actor_user_id=doctor_ctx.staff.user.user_id,
        confirmed_transcript=payload.confirmed_transcript,
        locale=payload.locale.value,
    )


@router.post("/{encounter_id}/dictation/{dictation_id}/apply")
def doctor_dictation_apply(
    encounter_id: UUID,
    dictation_id: UUID,
    payload: DictationApplyRequest,
    response: Response,
    doctor_ctx: DoctorContext = Depends(require_doctor_context("clinical:write")),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return apply_dictation_draft(
        db,
        hospital_id=doctor_ctx.staff.hospital.hospital_id,
        encounter_id=encounter_id,
        dictation_id=dictation_id,
        doctor_id=doctor_ctx.doctor.doctor_id,
        actor_user_id=doctor_ctx.staff.user.user_id,
        accepted_fields=payload.accepted_fields,
        create_prescription_draft=payload.create_prescription_draft,
    )
