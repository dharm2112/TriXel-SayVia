from fastapi import FastAPI

from app.api.routes import directory, health, hospital, navigation

app = FastAPI(
    title="VoiceCare API",
    description="Hospital information API for the fictional VoiceCare prototype.",
    version="0.1.0",
)

app.include_router(health.router, prefix="/api/v1")
app.include_router(hospital.router, prefix="/api/v1")
app.include_router(directory.router, prefix="/api/v1")
app.include_router(navigation.router, prefix="/api/v1")
