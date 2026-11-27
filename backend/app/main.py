from fastapi import FastAPI

from app.api.routes import health, hospital

app = FastAPI(
    title="VoiceCare API",
    description="Hospital information API for the fictional VoiceCare prototype.",
    version="0.1.0",
)

app.include_router(health.router, prefix="/api/v1")
app.include_router(hospital.router, prefix="/api/v1")
