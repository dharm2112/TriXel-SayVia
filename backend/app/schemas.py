from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class HospitalInfoResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    hospital_id: UUID
    name: str
    address: str
    phone: str
    opening_hours: str
    timezone: str
    created_at: datetime
    updated_at: datetime
