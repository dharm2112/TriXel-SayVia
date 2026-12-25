# SAYVIA Known Limitations

1. **Azure Speech, Resend, and Razorpay Live Sandbox**: Credentials are not present in `.env`; automated tests use `httpx.MockTransport` and `fake_local` / `LocalMemoryEmailProvider`.
2. **Groq Free-Tier ITPM**: `qwen/qwen3.8-27b` on `on_demand` tier (`7000 ITPM`) can hit HTTP 429 on rapid consecutive calls; Gemini is configured as provisional primary in `render.yaml`.
3. **Process-Local Login Rate Limiter**: `InMemoryRateLimiter` in `app/api/routes/auth.py` is process-local (adequate for single-worker Render starter; multi-instance deployments should place rate limiting at the reverse proxy or shared Redis).
4. **Retention Policy**: Clinical/financial/audit retention windows are configurable and require organizational/legal sign-off before automated purging is enabled.
