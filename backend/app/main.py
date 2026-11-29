from fastapi import FastAPI
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.sessions import SessionMiddleware

from app.api.routes import (
    appointments,
    auth,
    directory,
    health,
    hospital,
    knowledge,
    navigation,
    patients,
    queue,
    staff,
    staff_catalog,
    voice,
)
from app.config import get_settings

settings = get_settings()
app = FastAPI(
    title="VoiceCare API",
    description="Hospital information API for the fictional VoiceCare prototype.",
    version="0.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_origin],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "X-CSRF-Token", "X-Hospital-ID", "X-Voice-Session"],
)
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.session_secret,
    session_cookie="voicecare_oidc_state",
    max_age=600,
    same_site="lax",
    https_only=settings.session_cookie_secure,
)

app.include_router(health.router, prefix="/api/v1")
app.include_router(hospital.router, prefix="/api/v1")
app.include_router(directory.router, prefix="/api/v1")
app.include_router(navigation.router, prefix="/api/v1")
app.include_router(auth.router, prefix="/api/v1")
app.include_router(staff.router, prefix="/api/v1")
app.include_router(patients.router, prefix="/api/v1")
app.include_router(appointments.router, prefix="/api/v1")
app.include_router(knowledge.router, prefix="/api/v1")
app.include_router(queue.router, prefix="/api/v1")
app.include_router(staff_catalog.router, prefix="/api/v1")
app.include_router(voice.router, prefix="/api/v1")
