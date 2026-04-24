"""Unit tests for `app.services.service_area.is_in_pune_service_area`.

Regression guard for plan Addendum 6 — the Wathar (17.58, 74.20) incident
where a pin ~100 km south of Pune was accepted as a delivery address.
"""

from __future__ import annotations

import pytest

from app.services.service_area import is_in_pune_service_area


@pytest.mark.parametrize(
    ("latitude", "longitude", "label"),
    [
        (18.5204, 73.8567, "Pune city centre (Shivajinagar)"),
        (18.5642, 73.7769, "Hinjewadi Phase 1"),
        (18.6298, 73.9143, "Chakan edge (north)"),
        (18.5739, 73.9040, "Wagholi edge (east)"),
        (18.4575, 73.9077, "Hadapsar"),
        (18.3600, 73.7000, "Saswad-ish (south-west corner)"),
    ],
)
def test_points_inside_bbox_accepted(
    latitude: float, longitude: float, label: str,
) -> None:
    assert is_in_pune_service_area(latitude, longitude), label


@pytest.mark.parametrize(
    ("latitude", "longitude", "label"),
    [
        (17.5811, 74.1994, "Wathar village, Satara district (the incident)"),
        (19.0760, 72.8777, "Mumbai"),
        (12.9716, 77.5946, "Bangalore"),
        (0.0, 0.0, "null-island default"),
        (18.20, 73.90, "just south of bbox (outside)"),
        (18.80, 73.90, "just north of bbox (outside)"),
        (18.52, 73.50, "just west of bbox (outside)"),
        (18.52, 74.20, "just east of bbox (outside)"),
    ],
)
def test_points_outside_bbox_rejected(
    latitude: float, longitude: float, label: str,
) -> None:
    assert not is_in_pune_service_area(latitude, longitude), label


@pytest.mark.parametrize(
    ("latitude", "longitude"),
    [
        (18.35, 73.65),   # south-west corner
        (18.70, 73.65),   # north-west corner
        (18.35, 74.05),   # south-east corner
        (18.70, 74.05),   # north-east corner
    ],
)
def test_bbox_edges_are_inclusive(latitude: float, longitude: float) -> None:
    """Exact bbox-edge points should be accepted — we use `<=` / `>=` not
    strict inequality so customers right on the boundary don't get an
    unlucky rejection.
    """
    assert is_in_pune_service_area(latitude, longitude)
