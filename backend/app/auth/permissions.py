from enum import StrEnum


class StaffRole(StrEnum):
    HOSPITAL_ADMIN = "hospital_admin"
    RECEPTIONIST = "receptionist"
    DOCTOR = "doctor"
    LABORATORY_STAFF = "laboratory_staff"
    PHARMACIST = "pharmacist"
    INVENTORY_MANAGER = "inventory_manager"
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
            "inventory:read",
            "inventory:product:manage",
            "inventory:batch:manage",
            "inventory:adjust:approve",
            "inventory:recall",
            "inventory:quarantine",
            "inventory:reports",
            "procurement:read",
            "procurement:approve",
            "suppliers:manage",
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
            "inventory:read",
        }
    ),
    StaffRole.LABORATORY_STAFF: frozenset(
        {"staff:access", "laboratory:read", "laboratory:write"}
    ),
    StaffRole.PHARMACIST: frozenset(
        {
            "staff:access",
            "pharmacy:access",
            "pharmacy:worklist:read",
            "prescriptions:read",
            "pharmacy:patient:verify",
            "pharmacy:prepare",
            "prescriptions:dispense",
            "pharmacy:clarification:create",
            "pharmacy:history:read",
            "pharmacy:dispense:correct",
            "inventory:read",
            "inventory:reserve",
            "inventory:count",
            "procurement:read",
        }
    ),
    StaffRole.INVENTORY_MANAGER: frozenset(
        {
            "staff:access",
            "inventory:read",
            "inventory:product:manage",
            "inventory:batch:manage",
            "inventory:receive",
            "inventory:reserve",
            "inventory:adjust",
            "inventory:transfer",
            "inventory:count",
            "inventory:recall",
            "inventory:quarantine",
            "inventory:reports",
            "procurement:read",
            "procurement:create",
            "suppliers:manage",
        }
    ),
    StaffRole.EMERGENCY_STAFF: frozenset({"staff:access", "emergency:manage"}),
}
