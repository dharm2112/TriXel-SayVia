import heapq
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_db
from app.models import Location, NavigationEdge
from app.schemas import (
    LocationResponse,
    RouteRequest,
    RouteResponse,
    RouteStepResponse,
)

router = APIRouter(prefix="/navigation", tags=["navigation"])


@router.get("/locations", response_model=list[LocationResponse])
def list_locations(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> list[LocationResponse]:
    try:
        locations = db.scalars(
            select(Location)
            .where(
                Location.hospital_id == settings.hospital_id,
                Location.is_active.is_(True),
            )
            .order_by(Location.floor_name, Location.name)
        ).all()
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "DATABASE_UNAVAILABLE", "message": "Map information is unavailable."},
        ) from exc

    return [LocationResponse.model_validate(location) for location in locations]


@router.post("/routes", response_model=RouteResponse)
def find_route(
    request: RouteRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> RouteResponse:
    try:
        locations = db.scalars(
            select(Location).where(
                Location.hospital_id == settings.hospital_id,
                Location.is_active.is_(True),
            )
        ).all()
        edges = db.scalars(
            select(NavigationEdge).where(
                NavigationEdge.hospital_id == settings.hospital_id,
            )
        ).all()
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "DATABASE_UNAVAILABLE", "message": "Route information is unavailable."},
        ) from exc

    locations_by_id = {location.location_id: location for location in locations}
    origin = locations_by_id.get(request.origin_location_id)
    destination = locations_by_id.get(request.destination_location_id)
    if origin is None or destination is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "LOCATION_NOT_FOUND", "message": "A selected location is unavailable."},
        )

    adjacency: dict[UUID, list[tuple[UUID, int]]] = {
        location_id: [] for location_id in locations_by_id
    }
    for edge in edges:
        if request.accessible_only and not edge.is_accessible:
            continue
        if edge.from_location_id not in locations_by_id or edge.to_location_id not in locations_by_id:
            continue
        adjacency[edge.from_location_id].append((edge.to_location_id, edge.distance_meters))
        if edge.is_bidirectional:
            adjacency[edge.to_location_id].append((edge.from_location_id, edge.distance_meters))

    distances = {origin.location_id: 0}
    previous: dict[UUID, tuple[UUID, int]] = {}
    pending = [(0, str(origin.location_id), origin.location_id)]

    while pending:
        distance, _, location_id = heapq.heappop(pending)
        if distance != distances.get(location_id):
            continue
        if location_id == destination.location_id:
            break
        for next_id, edge_distance in sorted(
            adjacency[location_id],
            key=lambda item: str(item[0]),
        ):
            new_distance = distance + edge_distance
            if next_id not in distances or new_distance < distances[next_id]:
                distances[next_id] = new_distance
                previous[next_id] = (location_id, edge_distance)
                heapq.heappush(pending, (new_distance, str(next_id), next_id))

    if destination.location_id not in distances:
        raise HTTPException(
            status_code=404,
            detail={"code": "ROUTE_NOT_FOUND", "message": "No configured route is available."},
        )

    path: list[tuple[Location, int]] = [(destination, 0)]
    current_id = destination.location_id
    while current_id != origin.location_id:
        previous_id, edge_distance = previous[current_id]
        path.append((locations_by_id[previous_id], edge_distance))
        current_id = previous_id
    path.reverse()

    steps = [
        RouteStepResponse(
            location_id=location.location_id,
            location_name=location.name,
            floor_name=location.floor_name,
            distance_from_previous_meters=distance_from_previous,
        )
        for location, distance_from_previous in path
    ]
    return RouteResponse(
        steps=steps,
        total_distance_meters=distances[destination.location_id],
        accessible_only=request.accessible_only,
    )
