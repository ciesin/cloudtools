# -*- coding: utf-8 -*-
"""
Compute per-feature best-fit map scales for fixed-size map frames (mm),
optionally honoring per-feature page orientation.

GeoPackage edition — uses GDAL/OGR Python bindings (osgeo.ogr / osgeo.osr).
No ArcPy required. Compatible with OSGeo4W, QGIS standalone Python, or any
conda/pip environment with GDAL installed.

What it does
------------
Given a polygon layer in a GeoPackage (or all polygon layers in a GPKG —
line/point layers are skipped automatically by geometry type), this script:
  * Reads an optional ORIENTATION field ("LANDSCAPE" or "PORTRAIT")
  * For each requested page size (e.g., A2, A0), computes the smallest map
    scale denominator that fully contains the feature's extent inside a fixed-
    size map frame, in mm. Orientation chooses whether the long edge is width
    (LANDSCAPE) or height (PORTRAIT).
  * Rounds UP to the nearest allowed scale from a whitelist (so it still fits).
  * Writes scales into INTEGER fields like "scale_a2", "scale_a0".

Usage
-----
  python x_optimizePageScales.py path/to.gpkg [--layer NAME]
      [--pages-to-calc a2,a0] [--scales-file path] [--min-scale N] [--max-scale N]
      [--margin-fraction F] [--skip-existing] [--no-overwrite] [--no-orientation] [--lenient]

  --layer       Process only this layer (default: every polygon layer in the GPKG)
  --pages-to-calc  Comma-separated keys from PAGES below (default: a2,a0)
  --margin-fraction  Safety margin shrinking the usable frame on each axis before
                   fitting (default: 0.03 = 3%), so the AOI never sits flush
                   against the neatline. Pass 0 to disable.

Notes
-----
- Extent-based fit (axis-aligned bounding box).
- If spatial reference is geographic (degrees), latitude-adjusted conversions
  are used, evaluated at the extent's own latitude closest to the equator
  (not the centroid) so ground width is never underestimated for shapes
  spanning a wide latitude range. Prefer a projected CRS for best accuracy.
- A configurable margin fraction (default 3%) shrinks the usable frame before
  fitting, so the computed scale leaves a visible gutter around the AOI
  instead of fitting it exactly flush against the frame edges.
- Changes are flushed when the dataset is closed at the end of each layer.
"""

import argparse
import os
import sys
import time
import math
from math import isfinite
from bisect import bisect_left
from collections import defaultdict
from typing import List, Dict, Tuple, Optional, Generator

try:
    from osgeo import ogr, osr
    ogr.UseExceptions()
    osr.UseExceptions()
except ImportError:
    print("ERROR: GDAL Python bindings (osgeo) not found.")
    print("  conda install gdal   OR   pip install gdal")
    sys.exit(1)


# ------------------------------ CONFIG --------------------------------------
# Fixed cartographic constants (not exposed on the CLI — see parse_args() for
# what is). Runtime values (INPUT_PATH, LAYER_NAME, PAGES_TO_CALC, ALLOWED_SCALES,
# MIN_SCALE, MAX_SCALE, SKIP_EXISTING, OVERWRITE_FIELDS, STRICT_VALIDATION,
# PARSE_ORIENTATION) are set as globals in main() from parsed CLI args.

# Orientation field (optional). If missing/blank/invalid -> assume LANDSCAPE
ORIENTATION_FIELD = "pageOrientation"  # expected values: LANDSCAPE or PORTRAIT

# Page sizes (mm). Keys become field suffixes.
# Dimensions are given per-orientation since LANDSCAPE/PORTRAIT map frames
# are not always the same aspect ratio simply rotated.
PAGES = {
    "a2": {
        "LANDSCAPE": {"width_mm": 472.0, "height_mm": 354.0},  # 4:3 aspect ratio
        "PORTRAIT":  {"width_mm": 405.0, "height_mm": 586.0},  # 5:6 aspect ratio
    },
    "a0": {
        "LANDSCAPE": {"width_mm": 944.0, "height_mm": 708.0},  # 4:3 aspect ratio
        "PORTRAIT":  {"width_mm": 831.0, "height_mm": 1038.0},  # 4:5 aspect ratio
    },
    # "a3": {
    #     "LANDSCAPE": {"width_mm": 354.0, "height_mm": 265.5},
    #     "PORTRAIT":  {"width_mm": 265.5, "height_mm": 354.0},
    # },
}

# Default allowed-scales whitelist file (denominators, one per line), beside
# this script. Override with --scales-file.
DEFAULT_SCALES_FILE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "grid3_scales.txt"
)

def _load_scales_from_file(filepath: str) -> List[int]:
    """Load allowed map scales from external text file (one per line)."""
    try:
        scales = []
        with open(filepath, 'r') as f:
            for line_num, line in enumerate(f, 1):
                line = line.strip()
                if not line or line.startswith('#'):
                    continue
                try:
                    scale = int(line)
                    if scale <= 0:
                        raise ValueError(f"Scale must be positive: {scale}")
                    scales.append(scale)
                except ValueError as e:
                    raise ValueError(f"Invalid scale on line {line_num}: '{line}' - {e}")
        if not scales:
            raise ValueError("No valid scales found in file")
        return sorted(scales)
    except FileNotFoundError:
        raise ValueError(f"Scales file not found: {filepath}")
    except Exception as e:
        raise ValueError(f"Error loading scales from {filepath}: {e}")

FALLBACK_SCALES = [
    1000, 2000, 3000, 4000, 5000, 10000, 20000, 30000, 40000, 50000,
    60000, 70000, 80000, 90000, 100000, 150000, 200000, 250000, 300000,
    350000, 400000, 450000, 500000, 600000, 700000, 800000, 900000,
    1000000, 1500000, 2000000, 2500000, 3000000, 4000000, 5000000,
]

# Field naming
FIELD_PREFIX = "scale_"  # Field names: {FIELD_PREFIX}{page_key}
FIELD_TYPE = "INTEGER"   # "INTEGER" (64-bit) or "REAL" for decimal scales
PROGRESS_INTERVAL = 100  # Print progress every N features

# --------------------------- END CONFIG -------------------------------------


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Compute per-feature best-fit map scales for polygon layers in a GeoPackage.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("gpkg_path", help="Path to the GeoPackage to mutate in place")
    parser.add_argument("--layer", default=None,
                        help="Process only this layer (default: all polygon layers in the GPKG)")
    parser.add_argument("--pages-to-calc", default="a2,a0",
                        help="Comma-separated page keys from PAGES (default: a2,a0)")
    parser.add_argument("--scales-file", default=DEFAULT_SCALES_FILE,
                        help=f"Allowed-scales whitelist, one per line (default: {DEFAULT_SCALES_FILE})")
    parser.add_argument("--min-scale", type=int, default=None, metavar="N")
    parser.add_argument("--max-scale", type=int, default=None, metavar="N")
    parser.add_argument("--margin-fraction", type=float, default=0.03, metavar="F",
                        help="Safety margin: shrink the usable frame by this fraction on "
                             "each axis before fitting, so the AOI never sits flush against "
                             "the neatline (default: 0.03 = 3%%). 0 disables the margin.")
    parser.add_argument("--skip-existing", action="store_true",
                        help="Skip features that already have a value > 0 in every output field")
    parser.add_argument("--no-overwrite", action="store_true",
                        help="Error instead of overwriting if output fields already exist")
    parser.add_argument("--no-orientation", action="store_true",
                        help="Ignore the orientation field; use LANDSCAPE for every feature")
    parser.add_argument("--lenient", action="store_true",
                        help="Warn and continue instead of stopping on a layer error")
    args = parser.parse_args()
    args.pages_to_calc = [k.strip() for k in args.pages_to_calc.split(",")]
    return args


class ScaleCalculator:
    """Encapsulates scale calculation logic with optimizations."""

    def __init__(self, allowed_scales: List[int], min_scale: Optional[int] = None,
                 max_scale: Optional[int] = None, margin_fraction: float = 0.0):
        self.allowed_scales = sorted(allowed_scales)
        self.min_scale = min_scale
        self.max_scale = max_scale
        self.margin_fraction = margin_fraction

    def round_up_to_allowed(self, required_scale: float) -> int:
        """Return smallest allowed scale >= required_scale (binary search)."""
        if self.min_scale and required_scale < self.min_scale:
            required_scale = self.min_scale
        if self.max_scale and required_scale > self.max_scale:
            required_scale = self.max_scale

        idx = bisect_left(self.allowed_scales, required_scale)
        if idx >= len(self.allowed_scales):
            # No allowed scale is large (zoomed-out) enough — this is the one
            # case where containment can't be guaranteed from the whitelist
            # alone, so flag it rather than silently returning the best we have.
            print(
                f"  WARNING: required scale 1:{required_scale:,.0f} exceeds the "
                f"largest allowed scale 1:{self.allowed_scales[-1]:,} — falling back "
                "to it, but the AOI's bounding box may not fully fit on the page."
            )
            return int(self.allowed_scales[-1])
        return int(self.allowed_scales[idx])

    def required_scale_for_extent(self, width_units: float, height_units: float,
                                   mm_per_unit_x: float, mm_per_unit_y: float,
                                   frame_w_mm: float, frame_h_mm: float) -> float:
        """Compute required scale denominator so the extent fits in the frame."""
        if width_units <= 0 or height_units <= 0:
            return float(self.allowed_scales[0])
        if frame_w_mm <= 0 or frame_h_mm <= 0:
            return float(self.allowed_scales[0])

        ground_width_mm = width_units * mm_per_unit_x
        ground_height_mm = height_units * mm_per_unit_y

        # Shrink the usable frame by the safety margin so the fitted extent
        # never sits flush against the neatline — the bare fit below is
        # otherwise exact-tangent (zero margin), with no room to absorb the
        # approximation error inherent in extent/CRS math, stroke widths, or
        # rounding up to the nearest allowed scale.
        usable_w_mm = frame_w_mm * (1.0 - self.margin_fraction)
        usable_h_mm = frame_h_mm * (1.0 - self.margin_fraction)
        if usable_w_mm <= 0 or usable_h_mm <= 0:
            usable_w_mm, usable_h_mm = frame_w_mm, frame_h_mm

        scale_for_width = ground_width_mm / usable_w_mm
        scale_for_height = ground_height_mm / usable_h_mm
        required_scale = max(scale_for_width, scale_for_height)

        if not isfinite(required_scale) or required_scale <= 0:
            return float(self.allowed_scales[0])
        return required_scale


def _meters_per_unit(srs: "osr.SpatialReference",
                     latitude: Optional[float] = None) -> Tuple[float, float]:
    """
    Return (meters_per_unit_x, meters_per_unit_y) for the given SRS.
    For geographic CRS, applies latitude-adjusted longitude conversion.
    """
    try:
        if srs.IsGeographic():
            meters_per_degree_y = 111319.0
            if latitude is not None:
                lat_rad = math.radians(abs(latitude))
                meters_per_degree_x = 111319.0 * math.cos(lat_rad)
            else:
                meters_per_degree_x = 111319.0
            return (meters_per_degree_x, meters_per_degree_y)
        else:
            mpu = srs.GetLinearUnits()
            if not mpu or mpu == 0:
                mpu = 1.0
            return (float(mpu), float(mpu))
    except Exception:
        return (1.0, 1.0)


def _conservative_latitude(min_lat: float, max_lat: float) -> float:
    """
    Return the latitude within [min_lat, max_lat] closest to the equator.

    For a geographic CRS, meters-per-degree-longitude shrinks as cos(lat)
    shrinks with |lat|. Using a single centroid latitude to convert a
    feature's longitude extent to ground meters underestimates the true
    ground width whenever the feature spans a wide latitude range — exactly
    the case for north-south (PORTRAIT) elongated shapes, since the edge
    closer to the equator is wider in real meters-per-degree than the
    centroid suggests. Evaluating cos(lat) at the closest-to-equator edge
    instead (maximum cos(lat) achievable anywhere inside the extent) means
    the resulting ground-width-in-mm is never an underestimate for any
    point inside the bounding box.
    """
    if min_lat <= 0.0 <= max_lat:
        return 0.0  # extent straddles the equator: cos(lat) maxes out at 1.0 there
    return min(abs(min_lat), abs(max_lat))


def _normalized_orientation(value: Optional[str]) -> str:
    """Return 'LANDSCAPE' or 'PORTRAIT'; default LANDSCAPE."""
    if not value:
        return "LANDSCAPE"
    v = str(value).strip().upper()
    return v if v in ("LANDSCAPE", "PORTRAIT") else "LANDSCAPE"


def _page_dims_mm(page_key: str, orientation: str) -> Tuple[float, float]:
    """Return (width_mm, height_mm) for page_key and orientation."""
    p = PAGES[page_key][orientation]
    return (float(p["width_mm"]), float(p["height_mm"]))


def _format_time(seconds: float) -> str:
    """Format seconds as human-readable time string."""
    if seconds < 60:
        return f"{seconds:.1f}s"
    elif seconds < 3600:
        return f"{int(seconds // 60)}m {int(seconds % 60)}s"
    else:
        return f"{int(seconds // 3600)}h {int((seconds % 3600) // 60)}m"


class ProgressTracker:
    """Track and report progress for large processing jobs."""

    def __init__(self, total: int, interval: int = 100):
        self.total = total
        self.interval = interval
        self.processed = 0
        self.start_time = time.time()
        self.last_report = 0

    def update(self, count: int = 1) -> None:
        self.processed += count
        if self.processed - self.last_report >= self.interval or self.processed == self.total:
            self._report()
            self.last_report = self.processed

    def _report(self) -> None:
        elapsed = time.time() - self.start_time
        pct = (self.processed / self.total * 100) if self.total > 0 else 0
        if self.processed > 0 and elapsed > 0:
            rate = self.processed / elapsed
            remaining = (self.total - self.processed) / rate if rate > 0 else 0
            print(
                f"  Progress: {self.processed:,}/{self.total:,} ({pct:.1f}%) | "
                f"Elapsed: {_format_time(elapsed)} | "
                f"Remaining: ~{_format_time(remaining)} | "
                f"Rate: {rate:.1f} feat/s"
            )
        else:
            print(f"  Progress: {self.processed:,}/{self.total:,} ({pct:.1f}%)")


# ----------------------------- OGR helpers ----------------------------------

def _ogr_field_type(type_name: str) -> int:
    """Map FIELD_TYPE config string to OGR field type constant."""
    mapping = {
        "INTEGER": ogr.OFTInteger64,
        "LONG":    ogr.OFTInteger64,
        "REAL":    ogr.OFTReal,
        "DOUBLE":  ogr.OFTReal,
    }
    t = mapping.get(type_name.upper())
    if t is None:
        print(f"WARNING: Unknown FIELD_TYPE '{type_name}'; defaulting to INTEGER")
        return ogr.OFTInteger64
    return t


def _ensure_field(layer: "ogr.Layer", field_name: str, ogr_type: int,
                  overwrite: bool = True) -> bool:
    """
    Create a field if it doesn't exist.
    Returns True if created, False if it already existed.
    Raises ValueError if overwrite=False and field already exists.
    """
    defn = layer.GetLayerDefn()
    idx = defn.GetFieldIndex(field_name)
    if idx >= 0:
        if not overwrite:
            raise ValueError(
                f"Field '{field_name}' already exists and OVERWRITE_FIELDS=False"
            )
        return False  # Already present; OGR doesn't need us to re-create it

    field_defn = ogr.FieldDefn(field_name, ogr_type)
    if ogr_type == ogr.OFTInteger64:
        field_defn.SetWidth(20)
    err = layer.CreateField(field_defn)
    if err != ogr.OGRERR_NONE:
        raise RuntimeError(f"Failed to create field '{field_name}' (OGR error {err})")
    return True


def _is_polygon_type(geom_type: int) -> bool:
    """Return True for (multi)polygon OGR geometry types."""
    flat = ogr.GT_Flatten(geom_type)
    return flat in (ogr.wkbPolygon, ogr.wkbMultiPolygon)


def _walk_polygon_layers(gpkg_path: str) -> Generator[str, None, None]:
    """Yield layer names for all polygon layers in the GeoPackage."""
    ds = ogr.Open(gpkg_path, 0)
    if ds is None:
        raise ValueError(f"Cannot open: {gpkg_path}")
    try:
        for i in range(ds.GetLayerCount()):
            lyr = ds.GetLayerByIndex(i)
            geom_type = lyr.GetGeomType()
            if geom_type == ogr.wkbUnknown:
                # Probe first feature to determine geometry type
                lyr.ResetReading()
                feat = lyr.GetNextFeature()
                if feat:
                    geom = feat.GetGeometryRef()
                    if geom and _is_polygon_type(geom.GetGeometryType()):
                        yield lyr.GetName()
            elif _is_polygon_type(geom_type):
                yield lyr.GetName()
    finally:
        ds = None


# ---------------------------- Core processing -------------------------------

def process_layer(gpkg_path: str, layer_name: str,
                  calculator: ScaleCalculator, summary_stats: Dict) -> None:
    """Process a single polygon layer: compute scales and write to fields."""
    print(f"\nProcessing layer: {layer_name}")

    # Open GPKG for writing (update mode)
    ds = ogr.Open(gpkg_path, 1)
    if ds is None:
        raise ValueError(
            f"Cannot open '{gpkg_path}' for writing. "
            "Check that the file is not locked by another process."
        )

    try:
        lyr = ds.GetLayerByName(layer_name)
        if lyr is None:
            raise ValueError(f"Layer '{layer_name}' not found in {gpkg_path}")

        # Spatial reference
        srs = lyr.GetSpatialRef()
        is_geographic = bool(srs and srs.IsGeographic())
        if is_geographic and srs:
            print(
                f"  WARNING: Spatial reference is geographic ({srs.GetName()}). "
                "Using latitude-adjusted conversions. "
                "Consider projecting to a CRS in meters for best accuracy."
            )

        # Orientation field
        defn = lyr.GetLayerDefn()
        parse_orient = str(PARSE_ORIENTATION).strip().lower() == "true"
        if not parse_orient:
            print("  PARSE_ORIENTATION='false' -> using LANDSCAPE for all features")
        has_orientation = parse_orient and (defn.GetFieldIndex(ORIENTATION_FIELD) >= 0)

        # Ensure output fields exist
        ogr_type = _ogr_field_type(FIELD_TYPE)
        out_field_names = []
        for key in PAGES_TO_CALC:
            fld = f"{FIELD_PREFIX}{key.lower()}"
            try:
                _ensure_field(lyr, fld, ogr_type, OVERWRITE_FIELDS)
                out_field_names.append(fld)
            except ValueError as e:
                if STRICT_VALIDATION:
                    raise
                print(f"  WARNING: {e}")
                return

        # Feature count
        feature_count = lyr.GetFeatureCount()
        if feature_count == 0:
            print(f"  WARNING: No features in layer '{layer_name}'")
            return
        print(f"  Features to process: {feature_count:,}")

        progress = ProgressTracker(feature_count, PROGRESS_INTERVAL)
        stats: Dict = {
            "processed": 0,
            "skipped": 0,
            "empty_geom": 0,
            "invalid_geom": 0,
            "scales": defaultdict(lambda: {"min": float("inf"), "max": 0, "sum": 0, "count": 0}),
        }
        debug_count = 0

        lyr.ResetReading()
        feature = lyr.GetNextFeature()

        while feature is not None:
            fid = feature.GetFID()
            geom = feature.GetGeometryRef()

            # Skip features that already have values
            if SKIP_EXISTING:
                has_values = all(
                    feature.GetField(fn) is not None and feature.GetField(fn) > 0
                    for fn in out_field_names
                )
                if has_values:
                    stats["skipped"] += 1
                    progress.update()
                    feature = lyr.GetNextFeature()
                    continue

            # Null / empty geometry
            if geom is None or geom.IsEmpty():
                stats["empty_geom"] += 1
                for fn in out_field_names:
                    feature.SetField(fn, int(calculator.allowed_scales[0]))
                lyr.SetFeature(feature)
                progress.update()
                feature = lyr.GetNextFeature()
                continue

            # Extent: GetEnvelope() -> (minX, maxX, minY, maxY)
            env = geom.GetEnvelope()
            width_units = env[1] - env[0]
            height_units = env[3] - env[2]

            # Meters-per-unit conversion
            if is_geographic and srs:
                # Use the latitude closest to the equator within the extent's
                # own latitude range, not the area centroid — see
                # _conservative_latitude(). Guards against underestimating
                # ground width for tall (PORTRAIT) shapes spanning a wide
                # latitude range.
                conservative_lat = _conservative_latitude(env[2], env[3])
                mpu_x, mpu_y = _meters_per_unit(srs, conservative_lat)
            elif srs:
                conservative_lat = None
                mpu_x, mpu_y = _meters_per_unit(srs)
            else:
                conservative_lat = None
                mpu_x = mpu_y = 1.0

            mm_per_unit_x = mpu_x * 1000.0
            mm_per_unit_y = mpu_y * 1000.0

            # Orientation
            orientation = "LANDSCAPE"
            if has_orientation:
                orientation = _normalized_orientation(feature.GetField(ORIENTATION_FIELD))

            # Debug output for first 3 features
            if debug_count < 3:
                print(f"\n  DEBUG - FID {fid}:")
                print(f"    Extent width:  {width_units:.6f} map units")
                print(f"    Extent height: {height_units:.6f} map units")
                if is_geographic:
                    print(f"    Conservative lat (nearest extent edge to equator): {conservative_lat:.4f}°")
                    print(f"    m/deg X (lon): {mpu_x:.2f}")
                    print(f"    m/deg Y (lat): {mpu_y:.2f}")
                else:
                    print(f"    Meters/unit:   {mpu_x:.2f}")
                print(f"    Orientation:   {orientation}")

            # Compute and write scales
            for i, key in enumerate(PAGES_TO_CALC):
                frame_w_mm, frame_h_mm = _page_dims_mm(key, orientation)
                required = calculator.required_scale_for_extent(
                    width_units, height_units,
                    mm_per_unit_x, mm_per_unit_y,
                    frame_w_mm, frame_h_mm,
                )
                rounded = calculator.round_up_to_allowed(required)
                feature.SetField(out_field_names[i], int(rounded))

                if debug_count < 3:
                    gw = width_units * mm_per_unit_x
                    gh = height_units * mm_per_unit_y
                    print(f"    Page {key}:")
                    print(f"      Frame:    {frame_w_mm:.1f} × {frame_h_mm:.1f} mm")
                    print(f"      Ground:   {gw/1000:.1f} × {gh/1000:.1f} m")
                    print(f"      Required: {required:.0f}   Rounded: 1:{rounded:,}")

                s = stats["scales"][key]
                s["min"] = min(s["min"], rounded)
                s["max"] = max(s["max"], rounded)
                s["sum"] += rounded
                s["count"] += 1

            lyr.SetFeature(feature)
            stats["processed"] += 1
            debug_count += 1
            progress.update()
            feature = lyr.GetNextFeature()

    finally:
        ds = None  # Closes dataset and flushes all pending writes to disk

    # Per-layer summary
    print(f"\n  Summary for '{layer_name}':")
    print(f"    Processed:  {stats['processed']:,}")
    if stats["skipped"]:
        print(f"    Skipped:    {stats['skipped']:,}")
    if stats["empty_geom"]:
        print(f"    Empty geom: {stats['empty_geom']:,}")
    if stats["invalid_geom"]:
        print(f"    Invalid geom: {stats['invalid_geom']:,}")
    print("    Scale ranges:")
    for key in PAGES_TO_CALC:
        s = stats["scales"][key]
        if s["count"] > 0:
            avg = s["sum"] / s["count"]
            print(f"      {key}: {s['min']:,} - {s['max']:,} (avg: {int(avg):,})")

    # Accumulate into global summary
    for key, value in stats.items():
        if key == "scales":
            for page_key, page_stats in value.items():
                if page_key not in summary_stats["scales"]:
                    summary_stats["scales"][page_key] = {
                        "min": float("inf"), "max": 0, "sum": 0, "count": 0
                    }
                ps = summary_stats["scales"][page_key]
                ps["min"] = min(ps["min"], page_stats["min"])
                ps["max"] = max(ps["max"], page_stats["max"])
                ps["sum"] += page_stats["sum"]
                ps["count"] += page_stats["count"]
        else:
            summary_stats[key] = summary_stats.get(key, 0) + value


# ----------------------------- Validation -----------------------------------

def validate_config() -> None:
    """Validate configuration settings before processing."""
    errors: List[str] = []
    warnings: List[str] = []

    if not os.path.isfile(INPUT_PATH):
        errors.append(f"Input path not found or not a file: {INPUT_PATH}")
    elif not INPUT_PATH.lower().endswith(".gpkg"):
        warnings.append(f"Input path does not end with .gpkg: {INPUT_PATH}")

    if LAYER_NAME and os.path.isfile(INPUT_PATH):
        ds = ogr.Open(INPUT_PATH, 0)
        if ds is not None:
            if ds.GetLayerByName(LAYER_NAME) is None:
                errors.append(f"Layer '{LAYER_NAME}' not found in {INPUT_PATH}")
            ds = None

    for k in PAGES_TO_CALC:
        if k not in PAGES:
            errors.append(f"Unknown page key in PAGES_TO_CALC: '{k}'")

    if not ALLOWED_SCALES:
        errors.append("ALLOWED_SCALES cannot be empty")
    elif any(s <= 0 for s in ALLOWED_SCALES):
        errors.append("ALLOWED_SCALES must contain only positive values")

    if MIN_SCALE and MAX_SCALE and MIN_SCALE > MAX_SCALE:
        errors.append(f"MIN_SCALE ({MIN_SCALE}) cannot be greater than MAX_SCALE ({MAX_SCALE})")

    if not (0.0 <= MARGIN_FRACTION < 1.0):
        errors.append(f"MARGIN_FRACTION must be in [0, 1); got {MARGIN_FRACTION}")

    p = str(PARSE_ORIENTATION).strip().lower()
    if p not in ("true", "false"):
        errors.append(f"PARSE_ORIENTATION must be 'true' or 'false' (got: {PARSE_ORIENTATION!r})")

    for w in warnings:
        print(f"WARNING: {w}")
    for e in errors:
        print(f"ERROR:   {e}")
    if errors:
        raise SystemExit(1)


# --------------------------------- Main -------------------------------------

def main() -> None:
    global INPUT_PATH, LAYER_NAME, PAGES_TO_CALC, ALLOWED_SCALES
    global SKIP_EXISTING, OVERWRITE_FIELDS, MIN_SCALE, MAX_SCALE, MARGIN_FRACTION
    global STRICT_VALIDATION, PARSE_ORIENTATION

    args = parse_args()
    INPUT_PATH = args.gpkg_path
    LAYER_NAME = args.layer
    PAGES_TO_CALC = args.pages_to_calc
    SKIP_EXISTING = args.skip_existing
    OVERWRITE_FIELDS = not args.no_overwrite
    MIN_SCALE = args.min_scale
    MAX_SCALE = args.max_scale
    MARGIN_FRACTION = args.margin_fraction
    STRICT_VALIDATION = not args.lenient
    PARSE_ORIENTATION = "false" if args.no_orientation else "true"

    try:
        ALLOWED_SCALES = _load_scales_from_file(args.scales_file)
    except Exception as e:
        print(f"WARNING: Could not load scales from file: {e}")
        print("WARNING: Using fallback hardcoded scale list")
        ALLOWED_SCALES = FALLBACK_SCALES

    start_time = time.time()

    print("=" * 70)
    print("OPTIMAL MAP SCALE CALCULATOR  —  GeoPackage Edition")
    print("=" * 70)

    print("\nValidating configuration...")
    validate_config()
    print("  Configuration valid")
    print(f"  Margin fraction: {MARGIN_FRACTION:.1%} (usable frame shrunk by this much on each axis)")

    calculator = ScaleCalculator(ALLOWED_SCALES, MIN_SCALE, MAX_SCALE, MARGIN_FRACTION)

    summary_stats: Dict = {
        "processed": 0,
        "skipped": 0,
        "empty_geom": 0,
        "scales": {},
        "layer_count": 0,
    }

    if LAYER_NAME:
        # Single named layer
        process_layer(INPUT_PATH, LAYER_NAME, calculator, summary_stats)
        summary_stats["layer_count"] = 1
    else:
        # Walk all polygon layers in the GPKG
        print(f"\nScanning for polygon layers in: {INPUT_PATH}")
        layer_names = list(_walk_polygon_layers(INPUT_PATH))
        if not layer_names:
            print("WARNING: No polygon layers found in the GeoPackage.")
            return
        print(f"Found {len(layer_names)} polygon layer(s): {', '.join(layer_names)}")

        for name in layer_names:
            try:
                process_layer(INPUT_PATH, name, calculator, summary_stats)
                summary_stats["layer_count"] += 1
            except Exception as e:
                if STRICT_VALIDATION:
                    raise
                print(f"ERROR processing '{name}': {e}")

    # Final summary
    elapsed = time.time() - start_time
    print("\n" + "=" * 70)
    print("PROCESSING COMPLETE")
    print("=" * 70)
    print(f"Total layers:   {summary_stats['layer_count']}")
    print(f"Total features: {summary_stats['processed']:,}")
    if summary_stats["skipped"]:
        print(f"Skipped:        {summary_stats['skipped']:,}")
    if summary_stats["empty_geom"]:
        print(f"Empty geometry: {summary_stats['empty_geom']:,}")

    print("\nOverall scale ranges:")
    for key in PAGES_TO_CALC:
        if key in summary_stats["scales"]:
            s = summary_stats["scales"][key]
            if s["count"] > 0:
                avg = s["sum"] / s["count"]
                print(f"  {key}: {s['min']:,} - {s['max']:,} (avg: {int(avg):,})")

    print(f"\nTotal processing time: {_format_time(elapsed)}")
    print("=" * 70)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:
        print(f"FATAL ERROR: {e}")
        import traceback
        traceback.print_exc()
        raise SystemExit(1)
