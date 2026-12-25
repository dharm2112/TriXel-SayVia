"""Reusable synthetic 2-hospital QA fixture seeder for SAYVIA-QA-HANDOFF (disposable PG17 only)."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import select

from app.auth.passwords import hash_password
from app.auth.permissions import StaffRole
from app.db import SessionLocal
from app.models import (
    Appointment,
    AppointmentSlot,
    Department,
    Doctor,
    Hospital,
    HospitalMembership,
    InventoryBalance,
    InventoryBatch,
    InventoryLocation,
    InventoryProduct,
    Patient,
    StaffUser,
)


def seed() -> None:
    with SessionLocal() as db:
        for label, h_name, phone in (
            ("A", "SayVia QA Hospital A", "+917900001001"),
            ("B", "SayVia QA Hospital B", "+917900002002"),
        ):
            hosp = db.scalar(select(Hospital).where(Hospital.name == h_name))
            if hosp is None:
                hosp = Hospital(
                    hospital_id=uuid4(),
                    name=h_name,
                    address=f"{label} QA Campus Road",
                    phone=phone,
                    opening_hours="09:00-17:00",
                    timezone="Asia/Kolkata",
                    is_active=True,
                )
                db.add(hosp)
                db.flush()

            dept = Department(
                hospital_id=hosp.hospital_id,
                name="Cardiology",
                description="Heart Care",
                is_active=True,
            )
            db.add(dept)
            db.flush()

            doc = Doctor(
                hospital_id=hosp.hospital_id,
                department_id=dept.department_id,
                display_name=f"Dr. QA {label}",
                specialty="Cardiology",
                profile_summary="QA Physician",
                is_active=True,
            )
            db.add(doc)
            db.flush()

            tomorrow = date.today() + timedelta(days=1)
            s_at = datetime.combine(tomorrow, time(9, 0), tzinfo=timezone.utc)
            slot = AppointmentSlot(
                hospital_id=hosp.hospital_id,
                doctor_id=doc.doctor_id,
                starts_at=s_at,
                ends_at=s_at + timedelta(minutes=15),
                status="available",
            )
            pat = Patient(
                hospital_id=hosp.hospital_id,
                full_name=f"QA Patient {label}",
                full_name_key=f"qa patient {label.lower()}",
                gender="female",
                mobile_number=f"+91999991000{1 if label == 'A' else 2}",
                status="active",
                identity_verification_status="verified",
            )
            db.add_all([slot, pat])
            db.flush()
            db.add(
                Appointment(
                    hospital_id=hosp.hospital_id,
                    patient_id=pat.patient_id,
                    doctor_id=doc.doctor_id,
                    slot_id=slot.slot_id,
                    starts_at=s_at,
                    ends_at=s_at + timedelta(minutes=15),
                    status="confirmed",
                )
            )

            loc = InventoryLocation(
                hospital_id=hosp.hospital_id,
                code=f"QA-{label}-MAIN",
                name=f"QA Pharmacy {label}",
                location_type="main_pharmacy",
                is_dispensable=True,
                is_active=True,
            )
            prod = InventoryProduct(
                hospital_id=hosp.hospital_id,
                sku=f"QA-{label}-AMOX",
                product_name="Amoxicillin 500mg",
                reorder_threshold=Decimal("20"),
                reorder_quantity=Decimal("100"),
                is_active=True,
            )
            db.add_all([loc, prod])
            db.flush()
            batch = InventoryBatch(
                hospital_id=hosp.hospital_id,
                product_id=prod.product_id,
                batch_number=f"QA-{label}-B1",
                expiry_date=date.today() + timedelta(days=180),
                status="available",
            )
            db.add(batch)
            db.flush()
            db.add(
                InventoryBalance(
                    hospital_id=hosp.hospital_id,
                    product_id=prod.product_id,
                    batch_id=batch.batch_id,
                    location_id=loc.location_id,
                    physical_quantity=Decimal("100"),
                    reserved_quantity=Decimal("0"),
                )
            )

            for prefix, role in (
                ("admin", StaffRole.HOSPITAL_ADMIN.value),
                ("doctor", StaffRole.DOCTOR.value),
                ("pharm", StaffRole.PHARMACIST.value),
                ("lab", StaffRole.LABORATORY_STAFF.value),
                ("billing", StaffRole.BILLING_MANAGER.value),
                ("inv", StaffRole.INVENTORY_MANAGER.value),
            ):
                email = f"{prefix}.{label.lower()}@qa.example.com"
                if db.scalar(select(StaffUser).where(StaffUser.email == email)) is None:
                    u = StaffUser(
                        email=email,
                        display_name=f"QA {prefix.title()} {label}",
                        password_hash=hash_password("QaTempPass123!"),
                        is_active=True,
                    )
                    db.add(u)
                    db.flush()
                    db.add(
                        HospitalMembership(
                            hospital_id=hosp.hospital_id,
                            user_id=u.user_id,
                            role=role,
                            is_active=True,
                        )
                    )
        db.commit()
        print("SAYVIA QA HANDOFF SEED COMPLETE (Hospital A & Hospital B)")


if __name__ == "__main__":
    seed()
