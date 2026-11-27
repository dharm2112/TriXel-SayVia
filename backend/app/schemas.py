from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from app.auth.permissions import StaffRole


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
    total_distance_meters: int
    accessible_only: bool
    steps: list[RouteStepResponse]


class MembershipSummary(BaseModel):
    membership_id: UUID
    hospital_id: UUID
    hospital_name: str
    role: StaffRole
    is_active: bool


class StaffIdentityResponse(BaseModel):
    user_id: UUID
    display_name: str
    email: str
    memberships: list[MembershipSummary]


class StaffDashboardResponse(BaseModel):
    user_id: UUID
    display_name: str
    hospital_id: UUID
    hospital_name: str
    role: StaffRole
    permissions: list[str]


class StaffMembershipCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    oidc_issuer: str = Field(min_length=1, max_length=512)
    oidc_subject: str = Field(min_length=1, max_length=255)
    email: EmailStr
    display_name: str = Field(min_length=1, max_length=160)
    role: StaffRole

    @field_validator("oidc_issuer", "oidc_subject", "display_name")
    @classmethod
    def reject_blank_identity_fields(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("This value cannot be blank.")
        return normalized


class StaffMembershipResponse(BaseModel):
    membership_id: UUID
    hospital_id: UUID
    user_id: UUID
    display_name: str
    email: str
    role: StaffRole
    is_active: bool
    account_active: bool


class StaffMembershipUpdate(BaseModel):
    role: StaffRole | None = None
    is_active: bool | None = None

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def require_a_change(self) -> "StaffMembershipUpdate":
        if self.role is None and self.is_active is None:
            raise ValueError("At least one membership field must be provided.")
        return self


class StaffUserStatusUpdate(BaseModel):
    is_active: bool

    model_config = ConfigDict(extra="forbid")
