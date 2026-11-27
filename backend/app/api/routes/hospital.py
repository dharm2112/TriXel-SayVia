from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_db
from app.models import Hospital
from app.schemas import HospitalInfoResponse

router = APIRouter(tags=["hospital"])


@router.get("/hospital-info", response_model=HospitalInfoResponse)
def get_hospital_info(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> HospitalInfoResponse:
    try:
        hospital = db.scalar(
            select(Hospital).where(
                Hospital.hospital_id == settings.hospital_id,
                Hospital.is_active.is_(True),
            )
        )
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "DATABASE_UNAVAILABLE", "message": "Hospital information is unavailable."},
        ) from exc

    if hospital is None:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "HOSPITAL_NOT_CONFIGURED",
                "message": "Hospital information is not configured.",
            },
        )

    return HospitalInfoResponse.model_validate(hospital)
