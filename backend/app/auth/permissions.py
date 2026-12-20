from enum import StrEnum


class StaffRole(StrEnum):
    HOSPITAL_ADMIN = "hospital_admin"
    RECEPTIONIST = "receptionist"
    DOCTOR = "doctor"
    LABORATORY_STAFF = "laboratory_staff"
    PHARMACIST = "pharmacist"
    EMERGENCY_STAFF = "emergency_staff"


ROLE_PERMISSIONS: dict[StaffRole, frozenset[str]] = {
    StaffRole.HOSPITAL_ADMIN: frozenset(
        {
            "staff:access",
            "staff:read",
            "staff:manage",
            "hospital:settings:manage",
            "patients:register",
            "patients:read",
            "patients:update",
            "appointments:read",
            "appointments:book",
            "appointments:cancel",
            "appointments:status:update",
        }
    ),
    StaffRole.RECEPTIONIST: frozenset(
        {
            "staff:access",
            "patients:register",
            "patients:read",
            "patients:update",
            "appointments:read",
            "appointments:book",
            "appointments:cancel",
            "appointments:status:update",
        }
    ),
    StaffRole.DOCTOR: frozenset(
        {
            "staff:access",
            "patients:read",
            "appointments:read",
            "appointments:manage",
            "appointments:status:update",
            "clinical:read",
            "clinical:write",
            "prescriptions:write",
        }
    ),
    StaffRole.LABORATORY_STAFF: frozenset(
        {"staff:access", "laboratory:read", "laboratory:write"}
    ),
    StaffRole.PHARMACIST: frozenset(
        {"staff:access", "prescriptions:read", "prescriptions:dispense"}
    ),
    StaffRole.EMERGENCY_STAFF: frozenset({"staff:access", "emergency:manage"}),
}
