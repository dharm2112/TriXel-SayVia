from app.models.base import Base
from app.models.catalog import Department, Doctor, Location, NavigationEdge
from app.models.hospital import Hospital

__all__ = ["Base", "Department", "Doctor", "Hospital", "Location", "NavigationEdge"]
