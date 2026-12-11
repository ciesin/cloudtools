#!/usr/bin/env python3
"""
Explode a single pagename/grid3id-enriched admin-level FlatGeobuf into
single-part polygons for atlas pagination.

GRID3's native per-level admin boundary files (after 0_mergeProvinces.py)
are already one feature per admin unit — not raw unprocessed fragments — so
no group-by dissolve is needed. This step only:
  - Explodes MULTIPOLYGON -> POLYGON (one row per disconnected part)
  - Absorbs tiny disconnected parts (lake islands, geometry fragments) into
    the nearest significant part by centroid distance, so they don't
    generate separate atlas pages. Controlled by --min-part-fraction
    (default 0.01 = 1% of the largest part's area; 0.0 disables absorption)
  - Recomputes Shape__Area and Shape__Length per part

Run 1_addPageName.py first to add pagename_*/grid3id_* fields.

Requires: geopandas>=1.0, shapely>=2.0, pyogrio

Usage:
  python 2_dissolveAdmin.py input.fgb output.fgb [--min-part-fraction 0.01]
"""

import argparse
import time
import warnings
from pathlib import Path

import geopandas as gpd
import pandas as pd


def fmt(t0: float) -> str:
    s = time.time() - t0
    return f"{s/60:.1f}m" if s >= 60 else f"{s:.1f}s"


def smart_explode(
    gdf: gpd.GeoDataFrame,
    min_part_fraction: float = 0.01,
) -> gpd.GeoDataFrame:
    """
    Explode MULTIPOLYGON rows to single-part rows, but absorb tiny parts
    (islands, lake fragments) into the nearest large part rather than giving
    them their own atlas page.

    A part is "tiny" if area < min_part_fraction * area_of_largest_part.
    Tiny parts are unioned into whichever large part has the nearest centroid,
    producing a MULTIPOLYGON that renders correctly on the same atlas page.
    """
    non_geom = [c for c in gdf.columns if c != "geometry"]
    rows: list[dict] = []
    absorbed_total = 0

    for _, row in gdf.iterrows():
        geom = row.geometry
        attrs = {c: row[c] for c in non_geom}

        # iterrows() coerces a missing geometry to float('nan'), not None
        if pd.isna(geom) or geom.is_empty:
            continue

        if geom.geom_type == "Polygon":
            rows.append({"geometry": geom, **attrs})
            continue

        # Sort parts largest -> smallest
        parts = sorted(geom.geoms, key=lambda p: p.area, reverse=True)
        threshold = parts[0].area * min_part_fraction

        large = [p for p in parts if p.area >= threshold]
        small = [p for p in parts if p.area < threshold]

        if not small:
            for part in large:
                rows.append({"geometry": part, **attrs})
            continue

        absorbed_total += len(small)
        # Absorb each tiny part into the nearest large part (centroid distance)
        accumulated = list(large)
        for spart in small:
            sc = spart.centroid
            nearest_i = min(range(len(accumulated)), key=lambda i: sc.distance(accumulated[i].centroid))
            accumulated[nearest_i] = accumulated[nearest_i].union(spart)

        for part in accumulated:
            rows.append({"geometry": part, **attrs})

    if absorbed_total:
        print(f"    absorbed {absorbed_total} tiny part(s) into nearest large part", flush=True)

    return gpd.GeoDataFrame(rows, geometry="geometry", crs=gdf.crs).reset_index(drop=True)


def explode_admin(src: Path, dst: Path, min_part_fraction: float = 0.01) -> int:
    print(f"Reading {src.name}...", flush=True)
    t = time.time()
    gdf = gpd.read_file(src, engine="pyogrio")
    print(f"  {len(gdf):,} features ({fmt(t)})", flush=True)

    gdf_exp = smart_explode(gdf, min_part_fraction=min_part_fraction)
    # Suppress geographic-CRS area warning — values are used only for relative ordering
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        gdf_exp["Shape__Area"] = gdf_exp.geometry.area
        gdf_exp["Shape__Length"] = gdf_exp.geometry.length

    dst.parent.mkdir(parents=True, exist_ok=True)
    gdf_exp.to_file(dst, driver="FlatGeobuf", engine="pyogrio")
    n = len(gdf_exp)
    print(f"  {n:,} atlas-page features -> {dst.name} ({fmt(t)})", flush=True)
    return n


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Explode a single admin-level FGB for atlas pagination.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("input", help="Input pagename/grid3id-enriched admin-level FGB")
    parser.add_argument("output", help="Output exploded FGB")
    parser.add_argument(
        "--min-part-fraction", type=float, default=0.01, metavar="F",
        help=(
            "Parts smaller than F × largest-part area are absorbed into the nearest "
            "large part (default: 0.01 = 1%%). Set 0.0 to disable (naive explode)."
        ),
    )
    args = parser.parse_args()

    explode_admin(Path(args.input), Path(args.output), args.min_part_fraction)


if __name__ == "__main__":
    main()
