import io
import math

import numpy as np
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession

from .estimation import estimate_points

# Simplified national outline used only as a clipping mask for the rendered surface.
POLAND_OUTLINE = np.array(
    [
        [14.12, 53.93], [14.35, 53.25], [14.15, 52.65], [14.58, 52.15],
        [14.68, 51.55], [15.02, 51.05], [15.58, 50.78], [16.10, 50.66],
        [16.60, 50.10], [17.20, 50.27], [17.72, 49.98], [18.60, 49.41],
        [19.48, 49.40], [20.20, 49.18], [21.08, 49.30], [22.10, 49.00],
        [22.84, 49.35], [23.10, 50.16], [23.70, 50.38], [24.15, 50.86],
        [23.65, 51.55], [23.72, 52.05], [23.20, 52.35], [23.85, 52.73],
        [23.78, 53.35], [23.30, 53.92], [22.55, 54.35], [21.30, 54.32],
        [20.10, 54.43], [19.45, 54.36], [18.95, 54.60], [18.10, 54.84],
        [17.05, 54.75], [16.20, 54.55], [15.20, 54.32], [14.12, 53.93],
    ],
    dtype=float,
)

COLOR_MAX = {"PM2.5": 75, "PM10": 120, "NO2": 120, "O3": 180, "SO2": 150, "CO": 10000}


def tile_lon_lat(z: int, x: int, y: int, size: int = 64) -> np.ndarray:
    pixels_x = x + (np.arange(size) + 0.5) / size
    pixels_y = y + (np.arange(size) + 0.5) / size
    grid_x, grid_y = np.meshgrid(pixels_x, pixels_y)
    scale = 2**z
    lon = grid_x / scale * 360.0 - 180.0
    n = math.pi - 2.0 * math.pi * grid_y / scale
    lat = np.degrees(np.arctan(np.sinh(n)))
    return np.column_stack((lat.ravel(), lon.ravel()))


def points_in_polygon(lon: np.ndarray, lat: np.ndarray, polygon: np.ndarray) -> np.ndarray:
    inside = np.zeros(lon.shape, dtype=bool)
    xj, yj = polygon[-1]
    for xi, yi in polygon:
        crossing = ((yi > lat) != (yj > lat)) & (
            lon < (xj - xi) * (lat - yi) / (yj - yi + 1e-12) + xi
        )
        inside ^= crossing
        xj, yj = xi, yi
    return inside


def colorize(values: np.ndarray, confidence: np.ndarray, pollutant: str) -> np.ndarray:
    normalized = np.clip(values / COLOR_MAX[pollutant], 0, 1)
    # green -> yellow -> orange -> red -> violet
    stops = np.array(
        [[32, 180, 92], [245, 210, 60], [241, 136, 42], [215, 48, 39], [126, 46, 142]],
        dtype=float,
    )
    position = normalized * (len(stops) - 1)
    lower = np.floor(position).astype(int)
    upper = np.minimum(lower + 1, len(stops) - 1)
    fraction = (position - lower)[:, None]
    rgb = stops[lower] * (1 - fraction) + stops[upper] * fraction
    alpha = np.clip(35 + confidence * 155, 0, 190)[:, None]
    return np.concatenate((rgb, alpha), axis=1).astype(np.uint8)


async def render_tile(
    session: AsyncSession, pollutant: str, z: int, x: int, y: int
) -> tuple[bytes, str | None]:
    sample_size = 64 if z <= 7 else 96 if z <= 10 else 128
    targets = tile_lon_lat(z, x, y, sample_size)
    result, _method, version, _measured_at = await estimate_points(session, pollutant, targets)
    mask = points_in_polygon(targets[:, 1], targets[:, 0], POLAND_OUTLINE)
    valid = mask & np.isfinite(result.values)
    pixels = np.zeros((len(targets), 4), dtype=np.uint8)
    if np.any(valid):
        pixels[valid] = colorize(result.values[valid], result.confidence[valid], pollutant)
    image = Image.fromarray(pixels.reshape(sample_size, sample_size, 4), "RGBA")
    image = image.resize((256, 256), Image.Resampling.BILINEAR)
    output = io.BytesIO()
    image.save(output, format="WEBP", lossless=True, method=4)
    return output.getvalue(), version

