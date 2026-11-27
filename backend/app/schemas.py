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


class DepartmentResponse(BaseModel):
    department_id: UUID
    name: str
    description: str


class DoctorResponse(BaseModel):
    doctor_id: UUID
    department_id: UUID
    department_name: str
    display_name: str
    specialty: str
    profile_summary: str


class LocationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    location_id: UUID
    floor_name: str
    name: str
    kind: str
    x: int
    y: int


class RouteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    origin_location_id: UUID
    destination_location_id: UUID
    accessible_only: bool = False


class RouteStepResponse(BaseModel):
    location_id: UUID
    location_name: str
    floor_name: str
    distance_from_previous_meters: int


class RouteResponse(BaseModel):
    steps: list[RouteStepResponse]
    total_distance_meters: int
    accessible_only: bool
