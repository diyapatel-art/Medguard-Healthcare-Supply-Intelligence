"""Deterministic Haversine distance and travel-time estimation utilities."""

import math


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Compute great-circle distance in kilometers between two coordinates."""
    earth_radius_km = 6371.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)

    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return round(earth_radius_km * c, 2)


def estimate_travel_minutes(distance_km: float, *, vehicle_type: str = "VAN") -> int:
    """Deterministic urban/semi-urban medical courier travel time estimate (minutes)."""
    speed_kmh = {
        "MOTORBIKE_BOX": 32.0,
        "COLD_CHAIN_VAN": 28.0,
        "VAN": 28.0,
        "REFRIGERATED_TRUCK": 24.0,
    }.get(vehicle_type, 28.0)
    handling_buffer_min = 12
    transit_min = (distance_km / speed_kmh) * 60.0
    return max(15, int(round(transit_min + handling_buffer_min)))
