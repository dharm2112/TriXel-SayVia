from enum import StrEnum


class StaffRole(StrEnum):
    HOSPITAL_ADMIN = "hospital_admin"
    HOSPITAL_OWNER = "hospital_owner"
    OPERATIONS_MANAGER = "operations_manager"
    DEPARTMENT_HEAD = "department_head"
    HR_MANAGER = "hr_manager"
    READ_ONLY_ANALYST = "read_only_analyst"
    AUDITOR = "auditor"
    RECEPTIONIST = "receptionist"
    DOCTOR = "doctor"
    LABORATORY_STAFF = "laboratory_staff"
    LABORATORY_REVIEWER = "laboratory_reviewer"
    LABORATORY_MANAGER = "laboratory_manager"
    PHARMACIST = "pharmacist"
    INVENTORY_MANAGER = "inventory_manager"
    CASHIER = "cashier"
    BILLING_MANAGER = "billing_manager"
    ACCOUNTANT = "accountant"
    EMERGENCY_STAFF = "emergency_staff"


ROLE_PERMISSIONS: dict[StaffRole, frozenset[str]] = {
    StaffRole.HOSPITAL_ADMIN: frozenset(
        {
            "staff:access",
            "staff:read",
            "staff:manage",
            "hospital:settings:manage",
            "admin:overview:read",
            "admin:hospital:manage",
            "admin:department:manage",
            "admin:doctor:manage",
            "admin:staff:manage",
            "admin:schedule:manage",
            "admin:leave:approve",
            "admin:resources:manage",
            "admin:settings:manage",
            "analytics:operations:read",
            "analytics:financial:read",
            "analytics:pharmacy:read",
            "analytics:laboratory:read",
            "analytics:staff:read",
            "analytics:export",
            "audit:read",
            "audit:export",
            "notifications:manage",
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
            "inventory:barcode:override",
            "procurement:read",
            "procurement:approve",
            "suppliers:manage",
            "billing:read",
            "billing:create",
            "billing:invoice:issue",
            "billing:invoice:void",
            "billing:payment:collect",
            "billing:payment:read",
            "billing:refund:request",
            "billing:refund:approve",
            "billing:discount:request",
            "billing:discount:approve",
            "billing:price:manage",
            "billing:advance:collect",
            "billing:credit:apply",
            "billing:shift:open",
            "billing:shift:close",
            "billing:reconciliation:read",
            "billing:reconciliation:manage",
            "billing:reports:read",
            "billing:audit:read",
            "laboratory:read",
            "laboratory:catalog:read",
            "laboratory:catalog:manage",
            "laboratory:order:read",
            "laboratory:worklist:read",
            "laboratory:audit:read",
            "analytics:laboratory:read",
        }
    ),
    StaffRole.RECEPTIONIST: frozenset(
        {
            "staff:access",
            "patients:read",
            "patients:register",
            "patients:update",
            "appointments:read",
            "appointments:book",
            "appointments:cancel",
            "appointments:status:update",
            "billing:read",
            "billing:create",
            "billing:invoice:issue",
            "billing:payment:read",
            "laboratory:catalog:read",
            "laboratory:order:read",
            "laboratory:appointment:manage",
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
            "billing:read",
            "billing:create",
            "laboratory:read",
            "laboratory:catalog:read",
            "laboratory:order:create",
            "laboratory:order:read",
            "laboratory:order:cancel",
            "laboratory:report:download",
            "laboratory:alert:acknowledge",
        }
    ),
    StaffRole.LABORATORY_STAFF: frozenset(
        {
            "staff:access",
            "laboratory:read",
            "laboratory:write",
            "laboratory:catalog:read",
            "laboratory:order:read",
            "laboratory:specimen:register",
            "laboratory:specimen:receive",
            "laboratory:specimen:reject",
            "laboratory:worklist:read",
            "laboratory:result:enter",
            "laboratory:report:download",
            "laboratory:appointment:manage",
            "billing:read",
            "billing:create",
        }
    ),
    StaffRole.LABORATORY_REVIEWER: frozenset(
        {
            "staff:access",
            "laboratory:read",
            "laboratory:catalog:read",
            "laboratory:order:read",
            "laboratory:worklist:read",
            "laboratory:result:review",
            "laboratory:result:approve",
            "laboratory:report:release",
            "laboratory:report:amend",
            "laboratory:report:download",
            "laboratory:alert:acknowledge",
            "laboratory:audit:read",
        }
    ),
    StaffRole.LABORATORY_MANAGER: frozenset(
        {
            "staff:access",
            "laboratory:read",
            "laboratory:write",
            "laboratory:catalog:read",
            "laboratory:catalog:manage",
            "laboratory:order:read",
            "laboratory:order:cancel",
            "laboratory:specimen:register",
            "laboratory:specimen:receive",
            "laboratory:specimen:reject",
            "laboratory:worklist:read",
            "laboratory:result:enter",
            "laboratory:result:review",
            "laboratory:result:approve",
            "laboratory:report:release",
            "laboratory:report:amend",
            "laboratory:report:download",
            "laboratory:alert:acknowledge",
            "laboratory:appointment:manage",
            "laboratory:audit:read",
            "analytics:laboratory:read",
            "billing:read",
            "billing:create",
        }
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
            "billing:read",
            "billing:create",
            "billing:invoice:issue",
            "billing:payment:read",
            "analytics:pharmacy:read",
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
            "inventory:barcode:override",
            "procurement:read",
            "procurement:create",
            "suppliers:manage",
            "analytics:pharmacy:read",
        }
    ),
    StaffRole.CASHIER: frozenset(
        {
            "staff:access",
            "patients:read",
            "appointments:read",
            "billing:read",
            "billing:create",
            "billing:invoice:issue",
            "billing:payment:collect",
            "billing:payment:read",
            "billing:refund:request",
            "billing:discount:request",
            "billing:advance:collect",
            "billing:credit:apply",
            "billing:shift:open",
            "billing:shift:close",
        }
    ),
    StaffRole.BILLING_MANAGER: frozenset(
        {
            "staff:access",
            "patients:read",
            "appointments:read",
            "billing:read",
            "billing:create",
            "billing:invoice:issue",
            "billing:invoice:void",
            "billing:payment:collect",
            "billing:payment:read",
            "billing:refund:request",
            "billing:refund:approve",
            "billing:discount:request",
            "billing:discount:approve",
            "billing:price:manage",
            "billing:advance:collect",
            "billing:credit:apply",
            "billing:shift:open",
            "billing:shift:close",
            "billing:reconciliation:read",
            "billing:reconciliation:manage",
            "billing:reports:read",
            "billing:audit:read",
            "analytics:financial:read",
            "analytics:export",
        }
    ),
    StaffRole.ACCOUNTANT: frozenset(
        {
            "staff:access",
            "patients:read",
            "billing:read",
            "billing:payment:read",
            "billing:reconciliation:read",
            "billing:reconciliation:manage",
            "billing:reports:read",
            "billing:audit:read",
            "analytics:financial:read",
            "analytics:export",
            "audit:read",
        }
    ),
    StaffRole.EMERGENCY_STAFF: frozenset({"staff:access", "emergency:manage"}),
}

ROLE_PERMISSIONS[StaffRole.HOSPITAL_OWNER] = ROLE_PERMISSIONS[StaffRole.HOSPITAL_ADMIN]
ROLE_PERMISSIONS[StaffRole.OPERATIONS_MANAGER] = frozenset(
    {
        "staff:access",
        "staff:read",
        "admin:overview:read",
        "admin:department:manage",
        "admin:doctor:manage",
        "admin:schedule:manage",
        "admin:leave:approve",
        "admin:resources:manage",
        "analytics:operations:read",
        "analytics:pharmacy:read",
        "analytics:laboratory:read",
        "analytics:staff:read",
        "analytics:export",
        "notifications:manage",
        "patients:read",
        "appointments:read",
        "appointments:manage",
        "laboratory:catalog:read",
        "laboratory:catalog:manage",
        "laboratory:appointment:manage",
        "laboratory:order:read",
    }
)
ROLE_PERMISSIONS[StaffRole.DEPARTMENT_HEAD] = frozenset(
    {
        "staff:access",
        "staff:read",
        "admin:overview:read",
        "admin:schedule:manage",
        "admin:leave:approve",
        "analytics:operations:read",
        "analytics:staff:read",
        "patients:read",
        "appointments:read",
    }
)
ROLE_PERMISSIONS[StaffRole.HR_MANAGER] = frozenset(
    {
        "staff:access",
        "staff:read",
        "staff:manage",
        "admin:overview:read",
        "admin:staff:manage",
        "admin:schedule:manage",
        "admin:leave:approve",
        "analytics:staff:read",
        "audit:read",
    }
)
ROLE_PERMISSIONS[StaffRole.READ_ONLY_ANALYST] = frozenset(
    {
        "staff:access",
        "admin:overview:read",
        "analytics:operations:read",
        "analytics:financial:read",
        "analytics:pharmacy:read",
        "analytics:laboratory:read",
        "analytics:staff:read",
        "analytics:export",
    }
)
ROLE_PERMISSIONS[StaffRole.AUDITOR] = frozenset(
    {
        "staff:access",
        "staff:read",
        "admin:overview:read",
        "audit:read",
        "audit:export",
        "billing:audit:read",
        "laboratory:audit:read",
    }
)
