from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Department(Base):
    __tablename__ = "departments"
    __table_args__ = (
        UniqueConstraint("hospital_id", "department_id"),
        UniqueConstraint("hospital_id", "name"),
    )

    department_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(
        ForeignKey("hospitals.hospital_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(String(400), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class Doctor(Base):
    __tablename__ = "doctors"
    __table_args__ = (
        UniqueConstraint("hospital_id", "doctor_id"),
        UniqueConstraint("hospital_id", "department_id", "display_name"),
        ForeignKeyConstraint(
            ["hospital_id", "department_id"],
            ["departments.hospital_id", "departments.department_id"],
            ondelete="RESTRICT",
        ),
    )

    doctor_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(
        ForeignKey("hospitals.hospital_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    department_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    display_name: Mapped[str] = mapped_column(String(160), nullable=False)
    specialty: Mapped[str] = mapped_column(String(120), nullable=False)
    profile_summary: Mapped[str] = mapped_column(String(500), nullable=False)
    room_number: Mapped[str | None] = mapped_column(String(40), nullable=True)
    floor_number: Mapped[str | None] = mapped_column(String(40), nullable=True)
    building_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    wing: Mapped[str | None] = mapped_column(String(80), nullable=True)
    location_description: Mapped[str | None] = mapped_column(String(400), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class Location(Base):
    __tablename__ = "locations"
    __table_args__ = (UniqueConstraint("hospital_id", "location_id"),)

    location_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    hospital_id: Mapped[UUID] = mapped_column(
        ForeignKey("hospitals.hospital_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    floor_name: Mapped[str] = mapped_column(String(120), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    x: Mapped[int] = mapped_column(Integer, nullable=False)
    y: Mapped[int] = mapped_column(Integer, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class NavigationEdge(Base):
    __tablename__ = "navigation_edges"
    __table_args__ = (
        UniqueConstraint("hospital_id", "from_location_id", "to_location_id"),
        CheckConstraint("distance_meters > 0", name="ck_navigation_edges_positive_distance"),
        ForeignKeyConstraint(
            ["hospital_id", "from_location_id"],
            ["locations.hospital_id", "locations.location_id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["hospital_id", "to_location_id"],
            ["locations.hospital_id", "locations.location_id"],
            ondelete="CASCADE",
        ),
    )

    navigation_edge_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid4,
    )
    hospital_id: Mapped[UUID] = mapped_column(
        ForeignKey("hospitals.hospital_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    from_location_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    to_location_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    distance_meters: Mapped[int] = mapped_column(Integer, nullable=False)
    is_accessible: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_bidirectional: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
