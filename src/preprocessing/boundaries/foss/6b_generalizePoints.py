#!/usr/bin/env python3
"""
Generalise POI points at multiple map scales using DBSCAN clustering within
pagename_airesante zones.

For each scale, points within each airesante boundary are clustered by
geographic proximity (haversine distance). Within each cluster exactly one
point is retained. For themes with a tiering field (currently health
facilities, via esstype) the highest-tier point is kept; other themes (e.g.
settlement_names) have no tiering field yet, so every point is weighted
equally and thinning just keeps one point per cluster — a generic density
reduction until a real priority column is added for that theme. Unclustered
(noise) points are always kept.

Ported from X_HDBscan.py (arcpy-based). Key differences:
  - scikit-learn HDBSCAN instead of the standalone hdbscan package
  - Haversine metric on EPSG:4326 coordinates (no reprojection needed)
  - FlatGeobuf output instead of ESRI GDB
  - clusterPriority derived at runtime from esstype (when present) — no
    pre-computed field needed

Requires: scikit-learn>=1.3, geopandas>=1.0, pyogrio, numpy

Usage:
  python 6b_generalizePoints.py input_pagename.fgb output_dir/
      [--prefix GRID3_COD_health_facilities_v8_0_pagename]
      [--scales 10k,50k,100k,250k,500k,750k]

Input:  pagename-enriched point FGB (output of 6_spatialJoinPOI.py)
        Must contain: pagename_airesante, lat, lon (or geometry).
        esstype is used for tiering when present, but is not required.
Output: one FGB per scale, e.g.
        GRID3_COD_health_facilities_v8_0_pagename_gen_250k.fgb
"""

import argparse
import time
from pathlib import Path

import geopandas as gpd
import numpy as np
from sklearn.cluster import DBSCAN


EARTH_RADIUS_M = 6_371_000

# Priority mapping: lower number = higher priority = kept when cluster is thinned.
# Spellings match the actual esstype values in GRID3 COD health facilities data.
# Only consulted when the input has an 'esstype' column (health_facilities);
# themes without it get a uniform DEFAULT_PRIORITY — see _priority() below.
ESSTYPE_PRIORITY: dict[str, int] = {
    "Hôpital Général de Référence":      1,
    "Centre Hopitalier":                  2,   # data spelling (no accent on Hopitalier)
    "Hôpital":                            3,
    "Centre de Santé de Référence":       4,
    "Centre Médical":                     5,
    "Polyclinque":                        6,   # data spelling
    "Clinique":                           7,
    "Centre de Santé":                    8,
    "Bureau Central de la Zone de Santé": 9,
    "Dispensaire":                        10,
    "Poste de Santé":                     11,
    "Post de Santé":                      11,  # typo variant in source
    "Site Soin Communautaire":            12,
    "Autre":                              13,
    # None / unrecognised → 14 (lowest priority, filled below)
}
DEFAULT_PRIORITY = 14

SCALE_CONFIGS: dict[str, tuple[int, int] | None] = {
    "10k":  None,           # raw copy — no clustering
    "50k":  (1_000,  3),    # 1 km epsilon, min_cluster_size = 3
    "100k": (2_000,  3),
    "250k": (4_000,  3),
    "500k": (6_000,  3),
    "750k": (10_000, 3),
}


def fmt(t0: float) -> str:
    s = time.time() - t0
    return f"{s/60:.1f}m" if s >= 60 else f"{s:.1f}s"


def _priority(gdf: gpd.GeoDataFrame):
    """
    Per-row keep-priority (lower = kept preferentially within a cluster).

    Uses esstype tiering when the column is present (health_facilities).
    Themes without a tiering field yet (e.g. settlement_names) get a
    uniform priority, so thinning just keeps one point per cluster (the
    first in file order) — a placeholder until a real priority column is
    added for that theme.
    """
    if "esstype" in gdf.columns:
        return gdf["esstype"].map(ESSTYPE_PRIORITY).fillna(DEFAULT_PRIORITY).astype(int)
    return DEFAULT_PRIORITY


def generalize(
    gdf: gpd.GeoDataFrame,
    distance_m: int,
    min_cluster_size: int,
    pagename_col: str = "pagename_airesante",
) -> gpd.GeoDataFrame:
    """
    Return a subset of gdf with thinned points.

    Groups by pagename_col, runs HDBSCAN within each group using haversine
    distance, retains the highest-priority point per cluster and all noise
    (isolated) points.
    """
    epsilon_rad = distance_m / EARTH_RADIUS_M

    gdf = gdf.copy()
    gdf["_priority"] = _priority(gdf)

    # Use lat/lon columns if available, otherwise fall back to geometry centroid
    if "lat" in gdf.columns and "lon" in gdf.columns:
        lat = gdf["lat"].values
        lon = gdf["lon"].values
    else:
        lat = gdf.geometry.y.values
        lon = gdf.geometry.x.values

    keep_idx: list[int] = []

    for zone_id, group in gdf.groupby(pagename_col, sort=False):
        if len(group) < min_cluster_size:
            keep_idx.extend(group.index.tolist())
            continue

        coords_rad = np.radians(np.column_stack([lat[group.index], lon[group.index]]))
        # DBSCAN with haversine: eps in radians = distance_m / earth_radius_m.
        # Equivalent to HDBSCAN + cluster_selection_epsilon at a fixed scale, and
        # avoids a sklearn 1.9 bug with HDBSCAN + haversine + cluster_selection_epsilon.
        labels = DBSCAN(
            eps=epsilon_rad,
            min_samples=min_cluster_size,
            metric="haversine",
            algorithm="ball_tree",
        ).fit_predict(coords_rad)

        group = group.copy()
        group["_label"] = labels

        for label, cluster in group.groupby("_label", sort=False):
            if label == -1:
                # Noise — keep all isolated points
                keep_idx.extend(cluster.index.tolist())
            else:
                # Cluster — keep the highest-priority (lowest number) facility
                keep_idx.append(cluster["_priority"].idxmin())

    result = gdf.loc[keep_idx].drop(columns=["_priority", "_label"], errors="ignore")
    return result.reset_index(drop=True)


def run(
    src: Path,
    out_dir: Path,
    prefix: str,
    scales: list[str],
) -> None:
    t0 = time.time()
    print(f"Reading {src.name}...", flush=True)
    gdf = gpd.read_file(src, engine="pyogrio")
    n_in = len(gdf)
    print(f"  {n_in:,} features", flush=True)

    if "pagename_airesante" not in gdf.columns:
        raise ValueError(
            "Input FGB must have a 'pagename_airesante' column. "
            "Run 6_spatialJoinPOI.py first."
        )

    out_dir.mkdir(parents=True, exist_ok=True)

    for scale in scales:
        cfg = SCALE_CONFIGS.get(scale)
        if cfg is None and scale != "10k":
            print(f"  Unknown scale '{scale}', skipping", flush=True)
            continue

        out_path = out_dir / f"{prefix}_gen_{scale}.fgb"
        t = time.time()
        print(f"  [{scale}]", end=" ", flush=True)

        if cfg is None:
            # Raw copy
            gdf.to_file(out_path, driver="FlatGeobuf", engine="pyogrio")
            print(f"{n_in:,} features (raw copy) → {out_path.name} ({fmt(t)})", flush=True)
        else:
            distance_m, min_cluster_size = cfg
            result = generalize(gdf, distance_m, min_cluster_size)
            result.to_file(out_path, driver="FlatGeobuf", engine="pyogrio")
            pct = 100 * len(result) / n_in
            print(
                f"{len(result):,} / {n_in:,} features ({pct:.0f}%) "
                f"→ {out_path.name} ({fmt(t)})",
                flush=True,
            )

    print(f"\nDone ({fmt(t0)})", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generalise health facility points at multiple map scales.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("input", help="Pagename-enriched point FGB (from 6_spatialJoinPOI.py)")
    parser.add_argument("output_dir", help="Directory to write generalised FGBs")
    parser.add_argument(
        "--prefix",
        default=None,
        help="Output filename prefix (default: input stem)",
    )
    parser.add_argument(
        "--scales",
        default=",".join(SCALE_CONFIGS.keys()),
        help=f"Comma-separated scale labels to produce "
             f"(default: {','.join(SCALE_CONFIGS.keys())})",
    )
    args = parser.parse_args()

    src = Path(args.input)
    out_dir = Path(args.output_dir)
    prefix = args.prefix or src.stem
    scales = [s.strip() for s in args.scales.split(",")]

    run(src, out_dir, prefix, scales)


if __name__ == "__main__":
    main()
