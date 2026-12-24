from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.middleware.cors import CORSMiddleware

from app.api.routes import (
    admin,
    appointments,
    auth,
    billing,
    clinical_dictation,
    directory,
    doctor,
    health,
    hospital,
    inventory,
    knowledge,
    laboratory,
    navigation,
    patients,
    pharmacy,
    prescriptions,
    queue,
    staff,
    staff_catalog,
    tracking,
    voice,
)
from app.config import get_settings
from app.services.ws_queue import queue_ws_manager

settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if settings.app_environment != "test":
        queue_ws_manager.configure_postgres_sync(settings.database_url_unpooled or settings.database_url)
        await queue_ws_manager.start_listener()
    try:
        yield
    finally:
        await queue_ws_manager.stop_listener()


app = FastAPI(
    title="VoiceCare API",
    description="Hospital information API for the fictional VoiceCare prototype.",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_origin],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=[
        "Content-Type",
        "X-CSRF-Token",
        "X-Hospital-ID",
        "X-Voice-Session",
        "X-Tracking-Session",
        "Idempotency-Key",
    ],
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
app.include_router(tracking.router, prefix="/api/v1")
app.include_router(doctor.router, prefix="/api/v1")
app.include_router(clinical_dictation.router, prefix="/api/v1")
app.include_router(prescriptions.router, prefix="/api/v1")
app.include_router(pharmacy.router, prefix="/api/v1")
app.include_router(inventory.router, prefix="/api/v1")
app.include_router(billing.router, prefix="/api/v1")
app.include_router(laboratory.router, prefix="/api/v1")
app.include_router(admin.router, prefix="/api/v1")
app.include_router(voice.router, prefix="/api/v1")
