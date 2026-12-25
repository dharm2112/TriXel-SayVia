# SAYVIA Provider Verification Status

- **Gemini (`gemini-2.5-flash`)**: Verified live with synthetic non-PHI structured output across `en-IN`, `hi-IN`, `gu-IN`.
- **Groq (`qwen/qwen3.8-27b`)**: Verified live on `en-IN`; encountered `429 RateLimitError` (`7000 ITPM` tier limit) on back-to-back Hindi call. Configured as provisional backup behind Gemini.
- **Sarvam AI (`saaras:v4` / `bulbul:v4-flash`)**: Verified live TTS + STT round-trip across `en-IN`, `hi-IN`, `gu-IN`.
- **Azure Speech**: Mocked HTTP transport verified; live verification blocked pending `AZURE_SPEECH_KEY` and `AZURE_SPEECH_ENDPOINT`.
- **Resend Email**: Mocked HTTP transport (`Idempotency-Key`, `429` retry) verified; live verification blocked pending `RESEND_API_KEY`.
- **Razorpay**: Test-mode HMAC checkout & webhook signature verification tested; live test-mode API calls blocked pending `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET`.
