"""Pune Metropolitan Region service-area bounding box.

Plan Addendum 6. Used by the WhatsApp location-pin webhook dispatch path
to reject pins whose coordinates fall outside the service area before
they reach the agent graph. No spec polygon or pincode list exists; the
bbox is a pragmatic approximation of PMR that admits city + developed
metro edges (Chakan / Hinjewadi / Wagholi / Saswad) and rejects anything
materially outside.

If the bbox needs to change, edit the constants here and rebuild. Worth
tightening if we see out-of-area false-accepts, or widening if real
customers on the edges get false-rejected.
"""

from __future__ import annotations

# Rough PMR bbox — quoted to 2 decimal places because that's where WhatsApp's
# pin precision starts to matter (~1 km). Looser than Pune-city proper so
# that customers in Chakan / Wagholi / Saswad still place orders.
PUNE_LAT_MIN = 18.35   # Saswad / Narhe edge (south)
PUNE_LAT_MAX = 18.70   # Chakan / Talegaon edge (north)
PUNE_LNG_MIN = 73.65   # Pirangut / Hinjewadi edge (west)
PUNE_LNG_MAX = 74.05   # Wagholi / Loni Kalbhor edge (east)


def is_in_pune_service_area(latitude: float, longitude: float) -> bool:
    """Return True iff the coordinate is inside the Pune delivery bbox."""
    return (
        PUNE_LAT_MIN <= latitude <= PUNE_LAT_MAX
        and PUNE_LNG_MIN <= longitude <= PUNE_LNG_MAX
    )
