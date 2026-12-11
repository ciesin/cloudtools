#!/usr/bin/env python3
"""
Merge a theme's per-province GPKGs (GRID3's admin1-split ISO3 deliverable
layout) into one country-wide FlatGeobuf.

Before merging, checks that every input file shares the same field names,
field dtypes, CRS, and geometry type as the first file — raising with the
specific mismatch if any file differs, rather than silently concatenating
incompatible schemas.

Usage:
  python 0_mergeProvinces.py theme_dir/ output.fgb [--pattern "*.gpkg"]

theme_dir/ should contain one GPKG per province
(e.g. GRID3_COD_<Province>_<theme>_v10_0.gpkg), each with a single layer.
"""

import argparse
import time
from pathlib import Path

import geopandas as gpd
import pandas as pd
import pyogrio


def fmt(t0: float) -> str:
    s = time.time() - t0
    return f"{s/60:.1f}m" if s >= 60 else f"{s:.1f}s"


def _schema_of(path: Path) -> tuple:
    info = pyogrio.read_info(str(path))
    fields = frozenset(zip(info["fields"], info["dtypes"]))
    return (fields, str(info["crs"]), info["geometry_type"])


def check_schema(files: list[Path]) -> None:
    ref_fields, ref_crs, ref_geom = _schema_of(files[0])
    for f in files[1:]:
        fields, crs, geom = _schema_of(f)
        if fields != ref_fields or crs != ref_crs or geom != ref_geom:
            problems = []
            if fields != ref_fields:
                problems.append(f"fields differ: +{fields - ref_fields} -{ref_fields - fields}")
            if crs != ref_crs:
                problems.append(f"CRS differs: {crs!r} vs {ref_crs!r}")
            if geom != ref_geom:
                problems.append(f"geometry type differs: {geom!r} vs {ref_geom!r}")
            raise ValueError(
                f"Schema mismatch between {files[0].name} and {f.name}: " + "; ".join(problems)
            )


def merge_theme(theme_dir: Path, out_path: Path, pattern: str) -> None:
    files = sorted(theme_dir.glob(pattern))
    if not files:
        raise ValueError(f"No files matching {pattern!r} found in {theme_dir}")

    print(f"Checking schema across {len(files)} file(s) in {theme_dir.name}/...", flush=True)
    check_schema(files)
    print("  OK — all files share the same fields, dtypes, CRS, and geometry type", flush=True)

    t0 = time.time()
    parts = [gpd.read_file(f, engine="pyogrio") for f in files]
    merged = gpd.GeoDataFrame(pd.concat(parts, ignore_index=True), crs=parts[0].crs)
    print(f"  {len(merged):,} features from {len(files)} file(s) ({fmt(t0)})", flush=True)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    merged.to_file(out_path, driver="FlatGeobuf", engine="pyogrio")
    print(f"Written {out_path.name} ({fmt(t0)})", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Merge a theme's per-province GPKGs into one country-wide FGB.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("theme_dir", help="Directory of per-province GPKGs for one theme")
    parser.add_argument("output", help="Output merged FGB")
    parser.add_argument("--pattern", default="*.gpkg", help="Glob pattern (default: *.gpkg)")
    args = parser.parse_args()

    merge_theme(Path(args.theme_dir), Path(args.output), args.pattern)


if __name__ == "__main__":
    main()
