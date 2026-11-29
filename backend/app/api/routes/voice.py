from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from uuid import UUID
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_db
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
from app.services.llm import (
    FallbackLLMProvider,
    GeminiLLMAdapter,
    GroqLLMAdapter,
    LLMProvider,
    LocalOllamaLLMAdapter,
)
from app.services.doctor_location import handle_doctor_location_query
from app.services.orchestrator import orchestrate_voice_turn
from app.services.voice_booking import handle_voice_booking_or_queue_turn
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


def _build_single_llm_provider(name: str, settings: Settings) -> LLMProvider | None:
    if name == "ollama":
        return LocalOllamaLLMAdapter(settings)
    if name == "groq":
        return GroqLLMAdapter(settings)
    if name == "gemini":
        return GeminiLLMAdapter(settings)
    return None


def get_llm_provider(settings: Settings = Depends(get_settings)) -> LLMProvider | None:
    primary = _build_single_llm_provider(settings.llm_provider, settings)
    if primary is None:
        return None
    if settings.llm_fallback_provider != settings.llm_provider:
        fallback = _build_single_llm_provider(settings.llm_fallback_provider, settings)
        if fallback is not None:
            return FallbackLLMProvider([primary, fallback])
    return primary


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
        updated_booking_state = None
        if voice_session is not None:
            booking_handled = await handle_voice_booking_or_queue_turn(
                text=payload.text,
                language=payload.language,
                db=db,
                settings=settings,
                current_state=voice_session.booking_state,
            )
        else:
            booking_handled = None

        if booking_handled is not None:
            result, updated_booking_state = booking_handled
        else:
            location_handled = handle_doctor_location_query(
                db,
                settings=settings,
                text=payload.text,
                language=payload.language,
                booking_state=voice_session.booking_state if voice_session is not None else None,
            )
            if location_handled is not None:
                result, updated_booking_state = location_handled
            else:
                result = await orchestrate_voice_turn(
                    text=payload.text,
                    language=payload.language,
                    db=db,
                    settings=settings,
                    history=history,
                    llm_provider=llm,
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
