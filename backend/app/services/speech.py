import base64
import binascii
import json
from typing import Protocol
from xml.sax.saxutils import escape

import httpx

from app.config import Settings
from app.schemas import AssistantLanguage

TRANSCRIPTION_API_VERSION = "2025-10-15"
SARVAM_MAX_TTS_CHARS = 2500
VOICE_NAMES = {
    AssistantLanguage.GUJARATI: "gu-IN-DhwaniNeural",
    AssistantLanguage.HINDI: "hi-IN-SwaraNeural",
    AssistantLanguage.ENGLISH_INDIA: "en-IN-NeerjaNeural",
}


class SpeechServiceNotConfigured(Exception):
    pass


class SpeechProviderError(Exception):
    pass


class SpeechCreditsExhaustedError(SpeechProviderError):
    pass


class SpeechRateLimitedError(SpeechProviderError):
    pass


class SpeechProvider(Protocol):
    async def transcribe(self, audio: bytes, language: AssistantLanguage) -> str: ...

    async def synthesize(self, text: str, language: AssistantLanguage) -> bytes: ...


class AzureSpeechAdapter:
    synthesis_media_type = "audio/mpeg"

    def __init__(
        self,
        settings: Settings,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.settings = settings
        self.client = client

    @property
    def is_configured(self) -> bool:
        return bool(
            self.settings.azure_speech_key
            and self.settings.azure_speech_key.get_secret_value().strip()
            and self.settings.azure_speech_endpoint
        )

    async def transcribe(self, audio: bytes, language: AssistantLanguage) -> str:
        endpoint = self._endpoint()
        url = f"{endpoint}/speechtotext/transcriptions:transcribe"
        files = {"audio": ("voice.wav", audio, "audio/wav")}
        data = {"definition": json.dumps({"locales": [language.value]})}
        response = await self._post(
            url,
            headers=self._headers(),
            params={"api-version": TRANSCRIPTION_API_VERSION},
            files=files,
            data=data,
        )
        if response.status_code != 200:
            raise SpeechProviderError("Speech recognition provider returned an error.")

        try:
            result = response.json()
            phrases = result.get("combinedPhrases", []) if isinstance(result, dict) else []
            if not isinstance(phrases, list):
                raise ValueError("Invalid transcription phrase list.")
            texts = [
                phrase["text"].strip()
                for phrase in phrases
                if isinstance(phrase, dict)
                and isinstance(phrase.get("text"), str)
                and phrase["text"].strip()
            ]
        except (ValueError, AttributeError, TypeError, KeyError) as exc:
            raise SpeechProviderError("Speech recognition provider returned an invalid response.") from exc
        return " ".join(texts)[:500]

    async def synthesize(self, text: str, language: AssistantLanguage) -> bytes:
        url = f"{self._endpoint()}/tts/cognitiveservices/v1"
        voice_name = VOICE_NAMES[language]
        ssml = (
            f'<speak version="1.0" xml:lang="{language.value}">'
            f'<voice name="{voice_name}">{escape(text)}</voice></speak>'
        )
        response = await self._post(
            url,
            headers={
                **self._headers(),
                "Content-Type": "application/ssml+xml",
                "X-Microsoft-OutputFormat": "audio-24khz-48kbitrate-mono-mp3",
                "User-Agent": "VoiceCare",
            },
            content=ssml.encode("utf-8"),
        )
        if response.status_code != 200 or not response.content:
            raise SpeechProviderError("Speech synthesis provider returned an error.")
        return response.content

    def _endpoint(self) -> str:
        if not self.is_configured:
            raise SpeechServiceNotConfigured
        return str(self.settings.azure_speech_endpoint).rstrip("/")

    def _headers(self) -> dict[str, str]:
        if not self.is_configured:
            raise SpeechServiceNotConfigured
        return {
            "Ocp-Apim-Subscription-Key": self.settings.azure_speech_key.get_secret_value(),
        }

    async def _post(
        self,
        url: str,
        *,
        headers: dict[str, str],
        params: dict[str, str] | None = None,
        files: dict[str, tuple[str, bytes, str]] | None = None,
        data: dict[str, str] | None = None,
        content: bytes | None = None,
    ) -> httpx.Response:
        try:
            if self.client is not None:
                if files is not None:
                    return await self.client.post(
                        url,
                        headers=headers,
                        params=params,
                        files=files,
                        data=data,
                        timeout=30,
                    )
                return await self.client.post(
                    url,
                    headers=headers,
                    params=params,
                    content=content,
                    timeout=30,
                )
            async with httpx.AsyncClient(timeout=30) as client:
                if files is not None:
                    return await client.post(
                        url,
                        headers=headers,
                        params=params,
                        files=files,
                        data=data,
                    )
                return await client.post(
                    url,
                    headers=headers,
                    params=params,
                    content=content,
                )
        except httpx.HTTPError as exc:
            raise SpeechProviderError("Speech provider could not be reached.") from exc


class SarvamSpeechAdapter:
    def __init__(
        self,
        settings: Settings,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.settings = settings
        self.client = client

    @property
    def is_configured(self) -> bool:
        return bool(
            self.settings.sarvam_api_key
            and self.settings.sarvam_api_key.get_secret_value().strip()
        )

    @property
    def synthesis_media_type(self) -> str:
        return "audio/mpeg" if self.settings.sarvam_tts_output_codec == "mp3" else "audio/wav"

    async def transcribe(self, audio: bytes, language: AssistantLanguage) -> str:
        if not self.is_configured:
            raise SpeechServiceNotConfigured
        url = f"{self._base_url()}/speech-to-text"
        files = {"file": ("voice.wav", audio, "audio/wav")}
        data = {
            "model": self.settings.sarvam_stt_model,
            "language_code": language.value,
        }
        response = await self._post(url, headers=self._headers(), files=files, data=data)
        self._raise_for_status(response, "Speech recognition")

        try:
            result = response.json()
            transcript = result.get("transcript") if isinstance(result, dict) else None
            if not isinstance(transcript, str):
                raise ValueError("Missing transcript string.")
        except (ValueError, TypeError, AttributeError) as exc:
            raise SpeechProviderError("Speech recognition provider returned an invalid response.") from exc
        return transcript.strip()[:500]

    async def synthesize(self, text: str, language: AssistantLanguage) -> bytes:
        if not self.is_configured:
            raise SpeechServiceNotConfigured
        url = f"{self._base_url()}/text-to-speech"
        payload = {
            "text": text[:SARVAM_MAX_TTS_CHARS],
            "target_language_code": language.value,
            "model": self.settings.sarvam_tts_model,
            "speaker": self.settings.sarvam_tts_speaker,
            "output_audio_codec": self.settings.sarvam_tts_output_codec,
        }
        response = await self._post(
            url,
            headers={**self._headers(), "Content-Type": "application/json"},
            json_body=payload,
        )
        self._raise_for_status(response, "Speech synthesis")

        try:
            result = response.json()
            audios = result.get("audios") if isinstance(result, dict) else None
            if not isinstance(audios, list) or not audios or not isinstance(audios[0], str):
                raise ValueError("Missing base64 audio payload.")
            audio_bytes = base64.b64decode(audios[0], validate=True)
            if not audio_bytes:
                raise ValueError("Decoded audio payload is empty.")
        except (ValueError, TypeError, AttributeError, binascii.Error) as exc:
            raise SpeechProviderError("Speech synthesis provider returned an invalid audio payload.") from exc
        return audio_bytes

    def _base_url(self) -> str:
        return self.settings.sarvam_base_url.rstrip("/")

    def _headers(self) -> dict[str, str]:
        if not self.is_configured:
            raise SpeechServiceNotConfigured
        return {
            "api-subscription-key": self.settings.sarvam_api_key.get_secret_value(),
        }

    def _raise_for_status(self, response: httpx.Response, operation: str) -> None:
        if response.status_code == 200:
            return
        if response.status_code == 402:
            raise SpeechCreditsExhaustedError(f"{operation} provider credits exhausted.")
        if response.status_code == 429:
            raise SpeechRateLimitedError(f"{operation} provider rate limit exceeded.")
        raise SpeechProviderError(f"{operation} provider returned an error.")

    async def _post(
        self,
        url: str,
        *,
        headers: dict[str, str],
        files: dict[str, tuple[str, bytes, str]] | None = None,
        data: dict[str, str] | None = None,
        json_body: dict[str, str] | None = None,
    ) -> httpx.Response:
        try:
            if self.client is not None:
                return await self.client.post(
                    url,
                    headers=headers,
                    files=files,
                    data=data,
                    json=json_body,
                    timeout=30,
                )
            async with httpx.AsyncClient(timeout=30) as client:
                return await client.post(
                    url,
                    headers=headers,
                    files=files,
                    data=data,
                    json=json_body,
                )
        except httpx.HTTPError as exc:
            raise SpeechProviderError("Speech provider could not be reached.") from exc
