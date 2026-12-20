import re
from datetime import date, datetime
from enum import StrEnum
from typing import Any, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    StrictBool,
    StrictInt,
    StrictStr,
    field_validator,
    model_validator,
)

from app.auth.permissions import StaffRole


def normalize_patient_mobile_number(value: str) -> str:
    normalized = re.sub(r"[\s().-]", "", value)
    if not re.fullmatch(r"\+[1-9]\d{6,14}", normalized):
        raise ValueError("Enter a mobile number in international format, such as +919876543210.")
    return normalized


class PatientGender(StrEnum):
    FEMALE = "female"
    MALE = "male"
    NON_BINARY = "non_binary"
    OTHER = "other"
    PREFER_NOT_TO_SAY = "prefer_not_to_say"


class PatientStatus(StrEnum):
    ACTIVE = "active"
    INACTIVE = "inactive"


class AppointmentStatus(StrEnum):
    SCHEDULED = "scheduled"
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"
    COMPLETED = "completed"
    NO_SHOW = "no_show"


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
    room_number: str | None = None
    floor_number: str | None = None
    building_name: str | None = None
    wing: str | None = None
    location_description: str | None = None


class DoctorLocationResponse(BaseModel):
    doctor_id: UUID
    display_name: str
    specialty: str
    department_id: UUID
    department_name: str
    room_number: str | None = None
    floor_number: str | None = None
    building_name: str | None = None
    wing: str | None = None
    location_description: str | None = None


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


class AuthLoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class AuthPasswordChangeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=12, max_length=128)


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

    email: EmailStr
    display_name: str = Field(min_length=1, max_length=160)
    role: StaffRole
    password: str | None = Field(default=None, min_length=12, max_length=128)

    @field_validator("display_name")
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


class PatientRegistrationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_name: str = Field(min_length=1, max_length=160)
    date_of_birth: date
    gender: PatientGender
    mobile_number: str = Field(min_length=8, max_length=24)
    email: EmailStr | None = None
    address: str | None = Field(default=None, max_length=500)
    emergency_contact_name: str | None = Field(default=None, min_length=1, max_length=160)
    emergency_contact_mobile: str | None = Field(default=None, min_length=8, max_length=24)

    @field_validator("full_name")
    @classmethod
    def normalize_full_name(cls, value: str) -> str:
        normalized = " ".join(value.split())
        if not normalized:
            raise ValueError("Full name cannot be blank.")
        return normalized

    @field_validator("date_of_birth")
    @classmethod
    def reject_future_date_of_birth(cls, value: date) -> date:
        if value > date.today():
            raise ValueError("Date of birth cannot be in the future.")
        return value

    @field_validator("mobile_number", "emergency_contact_mobile")
    @classmethod
    def normalize_mobile_number(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return normalize_patient_mobile_number(value)

    @field_validator("address", "emergency_contact_name")
    @classmethod
    def normalize_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = " ".join(value.split())
        return normalized or None

    @model_validator(mode="after")
    def validate_emergency_contact_pair(self) -> "PatientRegistrationRequest":
        if bool(self.emergency_contact_name) != bool(self.emergency_contact_mobile):
            raise ValueError("Emergency contact name and mobile number must be provided together.")
        return self


class PatientUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_name: str | None = Field(default=None, min_length=1, max_length=160)
    date_of_birth: date | None = None
    gender: PatientGender | None = None
    mobile_number: str | None = Field(default=None, min_length=8, max_length=24)
    email: EmailStr | None = None
    address: str | None = Field(default=None, max_length=500)
    emergency_contact_name: str | None = Field(default=None, min_length=1, max_length=160)
    emergency_contact_mobile: str | None = Field(default=None, min_length=8, max_length=24)
    status: PatientStatus | None = None

    @field_validator("full_name")
    @classmethod
    def normalize_full_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = " ".join(value.split())
        if not normalized:
            raise ValueError("Full name cannot be blank.")
        return normalized

    @field_validator("date_of_birth")
    @classmethod
    def reject_future_date_of_birth(cls, value: date | None) -> date | None:
        if value is not None and value > date.today():
            raise ValueError("Date of birth cannot be in the future.")
        return value

    @field_validator("mobile_number", "emergency_contact_mobile")
    @classmethod
    def normalize_mobile_number(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return normalize_patient_mobile_number(value)

    @field_validator("address", "emergency_contact_name")
    @classmethod
    def normalize_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = " ".join(value.split())
        return normalized or None

    @model_validator(mode="after")
    def validate_changes(self) -> "PatientUpdateRequest":
        if not self.model_fields_set:
            raise ValueError("At least one patient field must be provided.")
        required_fields = {"full_name", "date_of_birth", "gender", "mobile_number", "status"}
        if any(
            field in self.model_fields_set and getattr(self, field) is None
            for field in required_fields
        ):
            raise ValueError("Required patient fields cannot be cleared.")
        contact_fields = {"emergency_contact_name", "emergency_contact_mobile"}
        if self.model_fields_set & contact_fields and not contact_fields.issubset(
            self.model_fields_set
        ):
            raise ValueError("Emergency contact name and mobile number must be updated together.")
        if bool(self.emergency_contact_name) != bool(self.emergency_contact_mobile):
            if self.model_fields_set & contact_fields:
                raise ValueError("Emergency contact name and mobile number must be provided together.")
        return self


class PatientSearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    patient_id: UUID | None = None
    name: str | None = Field(default=None, min_length=2, max_length=160)
    mobile_number: str | None = Field(default=None, min_length=8, max_length=24)

    @field_validator("name")
    @classmethod
    def normalize_search_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = " ".join(value.split())
        if len(normalized) < 2:
            raise ValueError("Name searches must contain at least two characters.")
        return normalized

    @field_validator("mobile_number")
    @classmethod
    def normalize_search_mobile(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return normalize_patient_mobile_number(value)

    @model_validator(mode="after")
    def require_search_filter(self) -> "PatientSearchRequest":
        if self.patient_id is None and self.name is None and self.mobile_number is None:
            raise ValueError("Provide a patient ID, name, or mobile number.")
        return self


class PatientSummaryResponse(BaseModel):
    patient_id: UUID
    full_name: str
    date_of_birth: date | None
    masked_mobile_number: str
    status: PatientStatus
    created_at: datetime


class PatientAppointmentHistoryItem(BaseModel):
    appointment_id: UUID
    department_name: str
    doctor_name: str
    starts_at: datetime
    ends_at: datetime
    status: AppointmentStatus


class PatientProfileResponse(BaseModel):
    patient_id: UUID
    full_name: str
    date_of_birth: date | None
    gender: PatientGender
    mobile_number: str
    email: EmailStr | None
    address: str | None
    emergency_contact_name: str | None
    emergency_contact_mobile: str | None
    status: PatientStatus
    created_at: datetime
    appointments: list[PatientAppointmentHistoryItem]


class DepartmentOption(BaseModel):
    department_id: UUID
    name: str


class DoctorOption(BaseModel):
    doctor_id: UUID
    department_id: UUID
    department_name: str
    display_name: str
    specialty: str


class AppointmentOptionsResponse(BaseModel):
    departments: list[DepartmentOption]
    doctors: list[DoctorOption]


class AppointmentSlotResponse(BaseModel):
    slot_id: UUID
    doctor_id: UUID
    doctor_name: str
    department_id: UUID
    department_name: str
    starts_at: datetime
    ends_at: datetime
    is_demo_schedule: bool


class AppointmentCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    patient_id: UUID
    department_id: UUID
    doctor_id: UUID
    slot_id: UUID


class AppointmentStatusUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: AppointmentStatus

    @field_validator("status")
    @classmethod
    def restrict_status_transition_targets(
        cls,
        value: AppointmentStatus,
    ) -> AppointmentStatus:
        if value not in {AppointmentStatus.CONFIRMED, AppointmentStatus.COMPLETED, AppointmentStatus.NO_SHOW}:
            raise ValueError("Use the cancel endpoint to cancel an appointment.")
        return value


class AppointmentResponse(BaseModel):
    appointment_id: UUID
    patient_id: UUID
    patient_name: str
    department_id: UUID
    department_name: str
    doctor_id: UUID
    doctor_name: str
    slot_id: UUID
    starts_at: datetime
    ends_at: datetime
    status: AppointmentStatus
    created_at: datetime


class AssistantLanguage(StrEnum):
    GUJARATI = "gu-IN"
    HINDI = "hi-IN"
    ENGLISH_INDIA = "en-IN"


AssistantTurnKind = Literal["answer", "human_help", "staff_assistance", "unavailable"]


class VoiceTranscriptionResponse(BaseModel):
    text: str = Field(max_length=500)
    language: AssistantLanguage


class AssistantTurnRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=500)
    language: AssistantLanguage
    session_id: UUID | None = None

    @field_validator("text")
    @classmethod
    def reject_blank_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Question cannot be blank.")
        return normalized


class AssistantTurnResponse(BaseModel):
    kind: AssistantTurnKind
    text: str
    language: AssistantLanguage
    source: str | None = None


class VoiceSynthesisRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=1000)
    language: AssistantLanguage

    @field_validator("text")
    @classmethod
    def reject_blank_speech_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Speech text cannot be blank.")
        return normalized


class VoiceSessionCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    language: AssistantLanguage
    consent_acknowledged: bool


class VoiceSessionCreateResponse(BaseModel):
    session_token: str
    language: AssistantLanguage
    expires_at: datetime
    idle_timeout_seconds: int
    max_turns: int


class KnowledgeDocumentCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    locale: AssistantLanguage
    source_label: str = Field(min_length=1, max_length=120)
    raw_text: str = Field(min_length=1, max_length=50000)
    effective_from: datetime | None = None
    effective_to: datetime | None = None

    @field_validator("title", "source_label", "raw_text")
    @classmethod
    def reject_blank_knowledge_fields(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Field cannot be blank.")
        return normalized


class KnowledgeDocumentApproveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    effective_from: datetime | None = None
    effective_to: datetime | None = None


class KnowledgeDocumentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    document_id: UUID
    hospital_id: UUID
    title: str
    locale: AssistantLanguage
    source_label: str
    version: int
    status: Literal["draft", "approved", "revoked", "superseded"]
    content_checksum: str
    effective_from: datetime | None = None
    effective_to: datetime | None = None
    created_at: datetime
    approved_at: datetime | None = None
    revoked_at: datetime | None = None


class WebsiteImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str = Field(min_length=8, max_length=500)
    locale: AssistantLanguage = AssistantLanguage.ENGLISH_INDIA


class WebsiteImportResponse(BaseModel):
    source_url: str
    collected_at: datetime
    created_count: int
    skipped_duplicates: int
    documents: list[KnowledgeDocumentResponse]


class Intent(StrEnum):
    GREETING = "greeting"
    HOSPITAL_INFO = "hospital_info"
    DEPARTMENT_DISCOVERY = "department_discovery"
    DOCTOR_DISCOVERY = "doctor_discovery"
    NAVIGATION = "navigation"
    PATIENT_WORKFLOW = "patient_workflow"
    APPOINTMENT_WORKFLOW = "appointment_workflow"
    MEDICAL_ADVICE = "medical_advice"
    EMERGENCY = "emergency"
    HUMAN_ASSISTANCE = "human_assistance"
    UNKNOWN = "unknown"


class ActionClass(StrEnum):
    NONE = "none"
    READ_ONLY = "read_only"
    TRANSACTION = "transaction"
    HUMAN_HELP = "human_help"
    UNSUPPORTED = "unsupported"


class ActionName(StrEnum):
    NONE = "none"
    GET_HOSPITAL_INFO = "get_hospital_info"
    LIST_DEPARTMENTS = "list_departments"
    LIST_DOCTORS = "list_doctors"
    FIND_CONFIGURED_ROUTE = "find_configured_route"
    REGISTER_PATIENT = "register_patient"
    LOOK_UP_APPOINTMENT = "look_up_appointment"
    BOOK_APPOINTMENT = "book_appointment"


class SafetyFlag(StrEnum):
    MEDICAL_ADVICE = "medical_advice"
    EMERGENCY = "emergency"
    UNCERTAIN_TRANSCRIPT = "uncertain_transcript"
    UNGROUNDED = "ungrounded"
    UNSUPPORTED_ACTION = "unsupported_action"


ParameterValue = StrictStr | StrictInt | StrictBool | None


class RetrievalPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    required: bool
    query: str | None = Field(default=None, max_length=500)


class LookupPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    required: bool
    operation: str | None = Field(default=None, max_length=80)
    parameters: dict[str, ParameterValue] = Field(default_factory=dict)


class ActionProposal(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: ActionName
    parameters: dict[str, ParameterValue] = Field(default_factory=dict)


class AssistantDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    detected_language: AssistantLanguage
    intent: Intent
    action_class: ActionClass
    retrieval: RetrievalPlan
    database_lookup: LookupPlan
    proposed_action: ActionProposal
    missing_information: list[str] = Field(default_factory=list, max_length=8)
    clarification_required: bool
    confirmation_required: bool
    response_text: str = Field(min_length=1, max_length=1000)
    safety_flags: list[SafetyFlag] = Field(default_factory=list)
    human_escalation_required: bool

    @model_validator(mode="after")
    def validate_cross_field_invariants(self) -> "AssistantDecision":
        if self.retrieval.required and not (self.retrieval.query and self.retrieval.query.strip()):
            raise ValueError("retrieval.query is required when retrieval.required is True.")
        if self.database_lookup.required and not (
            self.database_lookup.operation and self.database_lookup.operation.strip()
        ):
            raise ValueError(
                "database_lookup.operation is required when database_lookup.required is True."
            )
        if self.proposed_action.name == ActionName.NONE and self.proposed_action.parameters:
            raise ValueError("proposed_action.parameters must be empty when name is none.")
        if SafetyFlag.EMERGENCY in self.safety_flags:
            if not self.human_escalation_required or self.action_class != ActionClass.HUMAN_HELP:
                raise ValueError(
                    "Emergency decisions must require human_escalation_required and action_class='human_help'."
                )
        if SafetyFlag.MEDICAL_ADVICE in self.safety_flags:
            if self.action_class in {ActionClass.READ_ONLY, ActionClass.TRANSACTION}:
                raise ValueError(
                    "Medical advice decisions cannot use read_only or transaction action_class."
                )
        return self


class ExecutionStatus(StrEnum):
    NOT_REQUESTED = "not_requested"
    AWAITING_CLARIFICATION = "awaiting_clarification"
    AWAITING_CONFIRMATION = "awaiting_confirmation"
    REJECTED = "rejected"
    EXECUTED = "executed"
    FAILED = "failed"


class SourceReference(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    source_type: str
    source_id: str
    title: str
    version: str | None = None


class VoiceTurnRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=500)
    language: AssistantLanguage

    @field_validator("text")
    @classmethod
    def reject_blank_turn_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Question cannot be blank.")
        return normalized


class AssistantTurnResult(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    decision: AssistantDecision
    source_references: list[SourceReference] = Field(default_factory=list)
    execution_status: ExecutionStatus
    booking_metadata: dict[str, Any] | None = None
