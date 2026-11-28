from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from uuid import UUID
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_db
from app.schemas import (
    AssistantLanguage,
    AssistantTurnRequest,
    AssistantTurnResponse,
    VoiceSynthesisRequest,
    VoiceTranscriptionResponse,
)
from app.services.speech import (
    AzureSpeechAdapter,
    SpeechProvider,
    SpeechProviderError,
    SpeechServiceNotConfigured,
)
from app.services.voice_assistant import clear_conversation, respond_to_turn

MAX_AUDIO_BYTES = 2 * 1024 * 1024
router = APIRouter(prefix="/voice", tags=["voice"])


def get_speech_provider(settings: Settings = Depends(get_settings)) -> SpeechProvider:
    return AzureSpeechAdapter(settings)


@router.post("/transcribe", response_model=VoiceTranscriptionResponse)
async def transcribe_audio(
    request: Request,
    language: AssistantLanguage,
    response: Response,
    speech: SpeechProvider = Depends(get_speech_provider),
) -> VoiceTranscriptionResponse:
    response.headers["Cache-Control"] = "no-store"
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
    except SpeechProviderError as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "VOICE_TRANSCRIPTION_UNAVAILABLE", "message": "Voice recognition is temporarily unavailable."},
        ) from exc
    return VoiceTranscriptionResponse(text=text, language=language)


@router.post("/respond", response_model=AssistantTurnResponse)
def respond(
    request: AssistantTurnRequest,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AssistantTurnResponse:
    response.headers["Cache-Control"] = "no-store"
    try:
        return respond_to_turn(
            request.text,
            request.language,
            db,
            settings,
            session_id=request.session_id,
        )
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
    speech: SpeechProvider = Depends(get_speech_provider),
) -> Response:
    try:
        audio = await speech.synthesize(request.text, request.language)
    except SpeechServiceNotConfigured as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "VOICE_PROVIDER_NOT_CONFIGURED", "message": "Spoken responses are not configured."},
        ) from exc
    except SpeechProviderError as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "VOICE_SYNTHESIS_UNAVAILABLE", "message": "Spoken response is temporarily unavailable."},
        ) from exc
    return Response(
        content=audio,
        media_type="audio/mpeg",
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
