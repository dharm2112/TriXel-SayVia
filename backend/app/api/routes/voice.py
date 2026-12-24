from collections.abc import AsyncIterator
import hashlib
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_db
from app.ai.graph import run_voice_turn_graph
from app.ai.providers import build_llm_provider
from app.ai.unified_copilot import CopilotRoleContext, run_unified_copilot
from app.audio.preprocessing import SilentAudioError, preprocess_wav_audio_async
from app.auth.permissions import ROLE_PERMISSIONS, StaffRole
from app.auth.sessions import SESSION_COOKIE_NAME
from app.models import Appointment, Hospital, HospitalMembership, StaffSession, StaffUser
from app.schemas import (
    AssistantLanguage,
    AssistantTurnRequest,
    AssistantTurnResponse,
    AssistantTurnResult,
    VoiceSessionCreateRequest,
    VoiceSessionCreateResponse,
    VoiceSynthesisRequest,
    VoiceTranscriptionResponse,
    VoiceTurnRequest,
)
from app.services.llm import LLMProvider
from app.services.orchestrator import orchestrate_voice_turn

_DEFAULT_ORCHESTRATE_VOICE_TURN = orchestrate_voice_turn
from app.services.rate_limit import voice_rate_limiter
from app.services.speech import (
    AzureSpeechAdapter,
    SarvamSpeechAdapter,
    SpeechCreditsExhaustedError,
    SpeechProvider,
    SpeechProviderError,
    SpeechRateLimitedError,
    SpeechServiceNotConfigured,
)
from app.services.tracking import resolve_active_tracking_session
from app.services.voice_assistant import clear_conversation, is_emergency_text, respond_to_turn
from app.services.voice_sessions import (
    IDLE_TTL,
    MAX_SESSION_TURNS,
    VoiceSessionConsentRequired,
    VoiceSessionExpiredOrInvalid,
    clear_voice_session,
    create_voice_session,
    get_active_voice_session,
    record_voice_exchange,
    record_voice_turn,
)

MAX_AUDIO_BYTES = 2 * 1024 * 1024
router = APIRouter(prefix="/voice", tags=["voice"])


def _client_rate_key(request: Request, bucket: str) -> str:
    host = request.client.host if request.client else "unknown"
    return f"voice:{bucket}:{host}"


def _enforce_voice_rate_limit(request: Request, bucket: str) -> None:
    if not voice_rate_limiter.check(_client_rate_key(request, bucket)):
        raise HTTPException(
            status_code=429,
            detail={
                "code": "VOICE_RATE_LIMITED",
                "message": "Too many voice requests. Please wait a moment and try again.",
            },
        )


def get_speech_provider(settings: Settings = Depends(get_settings)) -> SpeechProvider:
    if settings.speech_provider == "sarvam":
        return SarvamSpeechAdapter(settings)
    return AzureSpeechAdapter(settings)


def get_llm_provider(settings: Settings = Depends(get_settings)) -> LLMProvider | None:
    return build_llm_provider(settings)


@router.post("/sessions", response_model=VoiceSessionCreateResponse, status_code=201)
def start_voice_session(
    payload: VoiceSessionCreateRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> VoiceSessionCreateResponse:
    response.headers["Cache-Control"] = "no-store"
    _enforce_voice_rate_limit(request, "sessions")
    try:
        session, token = create_voice_session(
            db,
            hospital_id=settings.hospital_id,
            locale=payload.language,
            consent_acknowledged=payload.consent_acknowledged,
        )
    except VoiceSessionConsentRequired as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "CONSENT_REQUIRED", "message": "Consent is required before starting a voice session."},
        ) from exc
    return VoiceSessionCreateResponse(
        session_token=token,
        language=AssistantLanguage(session.locale),
        expires_at=session.expires_at,
        idle_timeout_seconds=int(IDLE_TTL.total_seconds()),
        max_turns=MAX_SESSION_TURNS,
    )


@router.delete("/sessions/current", status_code=204)
def clear_current_voice_session(
    request: Request,
    x_voice_session: str | None = Header(default=None, alias="X-Voice-Session"),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Response:
    _enforce_voice_rate_limit(request, "sessions")
    if not x_voice_session:
        raise HTTPException(
            status_code=401,
            detail={"code": "SESSION_EXPIRED", "message": "Voice session is missing or expired."},
        )
    try:
        clear_voice_session(
            db,
            token=x_voice_session,
            hospital_id=settings.hospital_id,
        )
    except VoiceSessionExpiredOrInvalid as exc:
        raise HTTPException(
            status_code=401,
            detail={"code": "SESSION_EXPIRED", "message": "Voice session is invalid or expired."},
        ) from exc
    return Response(
        status_code=204,
        headers={"Cache-Control": "no-store"},
    )


@router.post("/transcribe", response_model=VoiceTranscriptionResponse)
async def transcribe_audio(
    request: Request,
    language: AssistantLanguage,
    response: Response,
    x_voice_session: str | None = Header(default=None, alias="X-Voice-Session"),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    speech: SpeechProvider = Depends(get_speech_provider),
) -> VoiceTranscriptionResponse:
    response.headers["Cache-Control"] = "no-store"
    _enforce_voice_rate_limit(request, "transcribe")
    if x_voice_session is not None:
        try:
            get_active_voice_session(
                db,
                token=x_voice_session,
                hospital_id=settings.hospital_id,
            )
        except VoiceSessionExpiredOrInvalid as exc:
            raise HTTPException(
                status_code=401,
                detail={"code": "SESSION_EXPIRED", "message": "Voice session is invalid or expired."},
            ) from exc
    content_type = request.headers.get("content-type", "").split(";", maxsplit=1)[0].lower()
    if content_type not in {"audio/wav", "audio/x-wav"}:
        raise HTTPException(
            status_code=415,
            detail={"code": "UNSUPPORTED_AUDIO_FORMAT", "message": "Send a WAV audio recording."},
        )
    content_length = request.headers.get("content-length")
    if content_length is not None and content_length.isdigit() and int(content_length) > MAX_AUDIO_BYTES:
        raise HTTPException(
            status_code=413,
            detail={"code": "AUDIO_TOO_LARGE", "message": "The recording must be shorter."},
        )

    audio = await _read_limited_body(request.stream())
    if not audio:
        raise HTTPException(
            status_code=422,
            detail={"code": "EMPTY_AUDIO", "message": "The recording was empty. Please try again."},
        )
    try:
        preprocessed = await preprocess_wav_audio_async(audio, settings)
        audio = preprocessed.wav_bytes
    except SilentAudioError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "EMPTY_AUDIO", "message": "No clear speech was detected. Please try again."},
        ) from exc
    try:
        text = await speech.transcribe(audio, language)
    except SpeechServiceNotConfigured as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "VOICE_PROVIDER_NOT_CONFIGURED", "message": "Voice recognition is not configured."},
        ) from exc
    except SpeechCreditsExhaustedError as exc:
        raise HTTPException(
            status_code=402,
            detail={"code": "VOICE_CREDITS_EXHAUSTED", "message": "Voice recognition credits are exhausted. Please use text input."},
        ) from exc
    except SpeechRateLimitedError as exc:
        raise HTTPException(
            status_code=429,
            detail={"code": "VOICE_RATE_LIMITED", "message": "Voice recognition is temporarily busy. Please use text input or try again."},
        ) from exc
    except SpeechProviderError as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "VOICE_TRANSCRIPTION_UNAVAILABLE", "message": "Voice recognition is temporarily unavailable."},
        ) from exc
    return VoiceTranscriptionResponse(text=text, language=language)


@router.post("/respond", response_model=AssistantTurnResponse)
def respond(
    request: AssistantTurnRequest,
    http_request: Request,
    response: Response,
    x_voice_session: str | None = Header(default=None, alias="X-Voice-Session"),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AssistantTurnResponse:
    response.headers["Cache-Control"] = "no-store"
    if not is_emergency_text(request.text):
        _enforce_voice_rate_limit(http_request, "respond")
    voice_session = None
    if x_voice_session is not None:
        try:
            voice_session = get_active_voice_session(
                db,
                token=x_voice_session,
                hospital_id=settings.hospital_id,
            )
        except VoiceSessionExpiredOrInvalid as exc:
            raise HTTPException(
                status_code=401,
                detail={"code": "SESSION_EXPIRED", "message": "Voice session is invalid or expired."},
            ) from exc
    try:
        turn_response = respond_to_turn(
            request.text,
            request.language,
            db,
            settings,
            session_id=request.session_id,
        )
        if voice_session is not None:
            record_voice_turn(
                db,
                session=voice_session,
                text=request.text,
                locale=request.language,
            )
        return turn_response
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "HOSPITAL_INFORMATION_UNAVAILABLE",
                "message": "Verified hospital information is temporarily unavailable.",
            },
        ) from exc


@router.post("/turns", response_model=AssistantTurnResult)
async def submit_voice_turn(
    payload: VoiceTurnRequest,
    http_request: Request,
    response: Response,
    x_voice_session: str | None = Header(default=None, alias="X-Voice-Session"),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    llm: LLMProvider | None = Depends(get_llm_provider),
) -> AssistantTurnResult:
    response.headers["Cache-Control"] = "no-store"
    if not is_emergency_text(payload.text):
        _enforce_voice_rate_limit(http_request, "turns")
    voice_session = None
    history: list[dict[str, str]] = []
    if x_voice_session is not None:
        try:
            voice_session = get_active_voice_session(
                db,
                token=x_voice_session,
                hospital_id=settings.hospital_id,
            )
            history = list(voice_session.turns or [])
        except VoiceSessionExpiredOrInvalid as exc:
            raise HTTPException(
                status_code=401,
                detail={"code": "SESSION_EXPIRED", "message": "Voice session is invalid or expired."},
            ) from exc
    try:
        if orchestrate_voice_turn is not _DEFAULT_ORCHESTRATE_VOICE_TURN:
            result = await orchestrate_voice_turn(
                text=payload.text,
                language=payload.language,
                db=db,
                settings=settings,
                history=history,
                llm_provider=llm,
            )
            updated_booking_state = None
        else:
            result, updated_booking_state = await run_voice_turn_graph(
                text=payload.text,
                language=payload.language,
                db=db,
                settings=settings,
                history=history,
                llm_provider=llm,
                booking_state=voice_session.booking_state if voice_session is not None else None,
                has_voice_session=voice_session is not None,
                voice_session_id=voice_session.session_id if voice_session is not None else None,
            )
        if voice_session is not None:
            record_voice_exchange(
                db,
                session=voice_session,
                user_text=payload.text,
                assistant_text=result.decision.response_text,
                locale=payload.language,
                booking_state=updated_booking_state,
            )
        return result
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "HOSPITAL_INFORMATION_UNAVAILABLE",
                "message": "Verified hospital information is temporarily unavailable.",
            },
        ) from exc


@router.delete("/session/{session_id}", status_code=204)
def end_conversation_session(session_id: UUID) -> Response:
    clear_conversation(session_id)
    return Response(
        status_code=204,
        headers={"Cache-Control": "no-store"},
    )


@router.post("/synthesize")
async def synthesize_speech(
    request: VoiceSynthesisRequest,
    http_request: Request,
    speech: SpeechProvider = Depends(get_speech_provider),
) -> Response:
    _enforce_voice_rate_limit(http_request, "synthesize")
    try:
        audio = await speech.synthesize(request.text, request.language)
    except SpeechServiceNotConfigured as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "VOICE_PROVIDER_NOT_CONFIGURED", "message": "Spoken responses are not configured."},
        ) from exc
    except SpeechCreditsExhaustedError as exc:
        raise HTTPException(
            status_code=402,
            detail={"code": "VOICE_CREDITS_EXHAUSTED", "message": "Spoken response credits are exhausted."},
        ) from exc
    except SpeechRateLimitedError as exc:
        raise HTTPException(
            status_code=429,
            detail={"code": "VOICE_RATE_LIMITED", "message": "Spoken responses are temporarily busy. Please read the text response."},
        ) from exc
    except SpeechProviderError as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "VOICE_SYNTHESIS_UNAVAILABLE", "message": "Spoken response is temporarily unavailable."},
        ) from exc
    return Response(
        content=audio,
        media_type=getattr(speech, "synthesis_media_type", "audio/mpeg"),
        headers={"Cache-Control": "no-store"},
    )


async def _read_limited_body(chunks: AsyncIterator[bytes]) -> bytes:
    content = bytearray()
    async for chunk in chunks:
        content.extend(chunk)
        if len(content) > MAX_AUDIO_BYTES:
            raise HTTPException(
                status_code=413,
                detail={"code": "AUDIO_TOO_LARGE", "message": "The recording must be shorter."},
            )
    return bytes(content)


class CopilotTurnRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    transcript: str = Field(min_length=1, max_length=2000)
    language: str = Field(default="en-IN", max_length=16)
    role_context: CopilotRoleContext = "public"
    session_id: UUID | None = None
    copilot_context: dict[str, Any] | None = None


def _resolve_optional_staff_identity(
    request: Request,
    db: Session,
    *,
    x_hospital_id: str | None,
) -> tuple[UUID | None, UUID | None, frozenset[str]]:
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if not token:
        return None, None, frozenset()
    if not x_hospital_id:
        raise HTTPException(
            status_code=403,
            detail={"code": "HOSPITAL_CONTEXT_REQUIRED", "message": "X-Hospital-ID header is required for staff copilot."},
        )
    try:
        hospital_uuid = UUID(x_hospital_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_HOSPITAL_ID", "message": "Invalid X-Hospital-ID header."},
        ) from exc

    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    session = db.scalar(
        select(StaffSession).where(
            StaffSession.token_hash == token_hash,
            StaffSession.revoked_at.is_(None),
            StaffSession.expires_at > datetime.now(timezone.utc),
        )
    )
    if session is None:
        raise HTTPException(
            status_code=401,
            detail={"code": "INVALID_SESSION", "message": "Staff session is invalid or expired."},
        )
    user = db.get(StaffUser, session.user_id)
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=401,
            detail={"code": "INVALID_SESSION", "message": "Staff session is invalid or expired."},
        )
    hospital = db.get(Hospital, hospital_uuid)
    membership = db.scalar(
        select(HospitalMembership).where(
            HospitalMembership.user_id == user.user_id,
            HospitalMembership.hospital_id == hospital_uuid,
            HospitalMembership.is_active.is_(True),
        )
    )
    if hospital is None or not hospital.is_active or membership is None:
        raise HTTPException(
            status_code=403,
            detail={"code": "HOSPITAL_ACCESS_DENIED", "message": "Access is not permitted."},
        )
    try:
        role = StaffRole(membership.role)
        perms = ROLE_PERMISSIONS.get(role, frozenset())
    except ValueError:
        perms = frozenset()
    return user.user_id, hospital_uuid, perms


@router.get("/capabilities")
def get_voice_capabilities(
    response: Response,
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return {
        "languages": [
            {
                "code": "en-IN",
                "label": "English (India)",
                "native_label": "English",
                "voices": ["anushka", "abhilash"],
                "default_voice": "anushka",
            },
            {
                "code": "hi-IN",
                "label": "Hindi (India)",
                "native_label": "हिन्दी",
                "voices": ["anushka", "abhilash"],
                "default_voice": "anushka",
            },
            {
                "code": "gu-IN",
                "label": "Gujarati (India)",
                "native_label": "ગુજરાતી",
                "voices": ["anushka", "abhilash"],
                "default_voice": "anushka",
            },
        ],
        "speech_speed": {
            "min": 0.75,
            "max": 1.5,
            "step": 0.05,
            "default": 1.0,
        },
        "features": {
            "noise_reduction": True,
            "unified_copilot": True,
            "barge_in_interruption": True,
            "speech_provider": settings.speech_provider,
        },
    }


@router.post("/copilot")
async def unified_voice_copilot_turn(
    body: CopilotTurnRequest,
    http_request: Request,
    response: Response,
    x_hospital_id: str | None = Header(default=None, alias="X-Hospital-ID"),
    x_tracking_session: str | None = Header(default=None, alias="X-Tracking-Session"),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    llm: LLMProvider | None = Depends(get_llm_provider),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    _enforce_voice_rate_limit(http_request, "copilot")

    staff_contexts = {
        "receptionist",
        "doctor",
        "pharmacist",
        "inventory",
        "laboratory",
        "billing",
        "admin",
    }

    actor_user_id: UUID | None = None
    resolved_hospital_id = settings.hospital_id
    permissions: frozenset[str] = frozenset()
    patient_id: UUID | None = None
    appointment_id: UUID | None = None

    if body.role_context in staff_contexts:
        actor_user_id, staff_hospital_id, permissions = _resolve_optional_staff_identity(
            http_request,
            db,
            x_hospital_id=x_hospital_id,
        )
        if actor_user_id is None or staff_hospital_id is None:
            raise HTTPException(
                status_code=401,
                detail={"code": "AUTHENTICATION_REQUIRED", "message": "Staff sign-in is required for this copilot context."},
            )
        resolved_hospital_id = staff_hospital_id
    elif body.role_context == "patient":
        if not x_tracking_session:
            raise HTTPException(
                status_code=401,
                detail={"code": "PATIENT_AUTH_REQUIRED", "message": "Tracking session required for private patient queries."},
            )
        t_session, _cred = resolve_active_tracking_session(
            db,
            hospital_id=resolved_hospital_id,
            session_token=x_tracking_session,
        )
        appt = db.get(Appointment, t_session.appointment_id)
        if appt is not None:
            appointment_id = appt.appointment_id
            patient_id = appt.patient_id

    history: list[dict[str, str]] = []
    booking_state: dict[str, Any] | None = None
    if body.session_id is not None:
        try:
            session_record = get_active_voice_session(db, body.session_id)
            if session_record is not None:
                history = list(session_record.history or [])
                booking_state = dict(session_record.booking_state or {})
        except VoiceSessionExpiredOrInvalid:
            history = []
            booking_state = None

    result = await run_unified_copilot(
        db,
        settings=settings,
        hospital_id=resolved_hospital_id,
        transcript=body.transcript,
        language=body.language,
        role_context=body.role_context,
        permissions=permissions,
        actor_user_id=actor_user_id,
        patient_id=patient_id,
        appointment_id=appointment_id,
        history=history,
        booking_state=booking_state,
        copilot_context=body.copilot_context,
        llm_provider=llm,
    )

    if body.session_id is not None:
        try:
            record_voice_exchange(
                db,
                session_id=body.session_id,
                user_text=body.transcript,
                assistant_text=str(result.get("response_text", "")),
                booking_state=result.get("updated_booking_state"),  # type: ignore[arg-type]
            )
            db.commit()
        except (VoiceSessionExpiredOrInvalid, VoiceSessionConsentRequired, SQLAlchemyError):
            db.rollback()

    return result
