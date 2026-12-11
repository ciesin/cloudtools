#!/usr/bin/env python3
"""
Add pagename_X and grid3id_X fields to a single admin-level FlatGeobuf
(province, antenne, zonesante, or airesante — auto-detected from columns).

Each GRID3 admin level ships its own grid3id, scoped to that level only (see
0_mergeProvinces.py for how a level's per-province files become one country
FGB). This script renames the file's own grid3id to grid3id_<own level>, and
optionally joins each coarser ancestor's grid3id from that ancestor's own
merged FGB — producing the full grid3id_province/antenne/zonesante/airesante
lineage wherever applicable to this file's level, since every descendant
level carries exactly one ancestor at each coarser level (airesante ->
zonesante -> antenne -> province is many-to-one going up).

pagename_X is computed for this file's own level and every ancestor level
whose name field is already present as a column on this same file (same
"clean(iso3_..._level)" convention as before) — e.g. an antenne-level file
gets both pagename_antenne and pagename_province from its own columns, no
ancestor file needed for that part.

Own level is auto-detected as the deepest of province < antenne < zonesante
< airesante whose identifying column (antenne/zonesante/airesante) is
present. An ancestor --*-fgb flag coarser than the own level is used; one at
or finer than the own level is ignored (e.g. --zonesante-fgb has no effect
when the input is already zonesante-level or coarser).

Requires: geopandas>=1.0, pyogrio

Usage:
  python 1_addPageName.py input.fgb [output.fgb]
      [--province-fgb province.fgb] [--antenne-fgb antenne.fgb] [--zonesante-fgb zonesante.fgb]
  If output.fgb is omitted, input.fgb is overwritten in place.
"""

import argparse
import re
import time
import unicodedata
from pathlib import Path

import geopandas as gpd


ADMIN_LEVELS = ["province", "antenne", "zonesante", "airesante"]

# ancestor level -> join key(s) shared between a descendant row and that
# ancestor's own merged FGB
ANCESTOR_JOIN_KEYS = {
    "province": ["prov_uid"],
    "antenne": ["prov_uid", "antenne"],
    "zonesante": ["zs_uid"],
}


def fmt(t0: float) -> str:
    s = time.time() - t0
    return f"{s/60:.1f}m" if s >= 60 else f"{s:.1f}s"


def clean_pagename(text: str) -> str:
    nfd = unicodedata.normalize("NFD", text)
    ascii_text = "".join(c for c in nfd if unicodedata.category(c) != "Mn")
    cleaned = ascii_text.replace(" ", "-")
    cleaned = re.sub(r'[\\/:*?"<>|]', "-", cleaned)
    cleaned = re.sub(r"-+", "-", cleaned)
    return cleaned.strip("-")


def detect_own_level(columns) -> str:
    """Deepest admin level whose identifying column is present. Every level's
    file has at least 'province', so this always resolves to something."""
    own = "province"
    for lvl in ADMIN_LEVELS[1:]:
        if lvl in columns:
            own = lvl
        else:
            break
    return own


def add_ancestor_grid3ids(
    gdf: gpd.GeoDataFrame,
    own_level: str,
    ancestor_fgbs: dict,
) -> gpd.GeoDataFrame:
    gdf = gdf.rename(columns={"grid3id": f"grid3id_{own_level}"})

    own_idx = ADMIN_LEVELS.index(own_level)
    for ancestor in ADMIN_LEVELS[:own_idx]:
        path = ancestor_fgbs.get(ancestor)
        if path is None:
            continue
        keys = ANCESTOR_JOIN_KEYS[ancestor]
        anc = gpd.read_file(path, engine="pyogrio", columns=keys + ["grid3id"], ignore_geometry=True)
        anc = anc.rename(columns={"grid3id": f"grid3id_{ancestor}"}).drop_duplicates(keys)
        gdf = gdf.merge(anc, on=keys, how="left")
        unmatched = gdf[f"grid3id_{ancestor}"].isna().sum()
        print(f"  grid3id_{ancestor}: joined via {'+'.join(keys)} ({unmatched} unmatched)", flush=True)

    return gdf


def add_pagename_fields(
    src: Path,
    dst: Path,
    province_fgb: Path | None = None,
    antenne_fgb: Path | None = None,
    zonesante_fgb: Path | None = None,
) -> None:
    print(f"Reading {src.name}...", flush=True)
    t = time.time()
    gdf = gpd.read_file(src, engine="pyogrio")
    print(f"  {len(gdf):,} features ({fmt(t)})", flush=True)

    own_level = detect_own_level(gdf.columns)
    levels_present = ADMIN_LEVELS[: ADMIN_LEVELS.index(own_level) + 1]
    print(f"Detected own level: {own_level}", flush=True)

    required = ["iso3", "prov_uid", "grid3id"] + levels_present
    missing = [c for c in required if c not in gdf.columns]
    if missing:
        raise ValueError(f"Missing required columns: {missing}")

    print("Computing pagename fields...", flush=True)
    for i, level in enumerate(levels_present):
        parts = ["iso3"] + levels_present[: i + 1]
        raw = gdf[parts].apply(lambda row: "_".join(str(v) for v in row), axis=1)
        gdf[f"pagename_{level}"] = raw.map(clean_pagename)
        print(f"  pagename_{level}: e.g. {gdf[f'pagename_{level}'].iloc[0]!r}", flush=True)

    print("Computing grid3id fields...", flush=True)
    ancestor_fgbs = {"province": province_fgb, "antenne": antenne_fgb, "zonesante": zonesante_fgb}
    gdf = add_ancestor_grid3ids(gdf, own_level, ancestor_fgbs)

    print(f"Writing {dst.name}...", flush=True)
    t = time.time()
    gdf.to_file(dst, driver="FlatGeobuf", engine="pyogrio")
    print(f"  {len(gdf):,} features written ({fmt(t)})", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Add pagename_X and grid3id_X fields to an admin-level FGB.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("input", help="Input admin-level FGB (province/antenne/zonesante/airesante)")
    parser.add_argument("output", nargs="?", default=None,
                        help="Output FGB (default: overwrite input)")
    parser.add_argument("--province-fgb", type=Path, default=None,
                        help="Province-level merged FGB; adds grid3id_province via prov_uid")
    parser.add_argument("--antenne-fgb", type=Path, default=None,
                        help="Antenne-level merged FGB; adds grid3id_antenne via prov_uid+antenne")
    parser.add_argument("--zonesante-fgb", type=Path, default=None,
                        help="Zonesante-level merged FGB; adds grid3id_zonesante via zs_uid")
    args = parser.parse_args()

    src = Path(args.input)
    dst = Path(args.output) if args.output else src
    add_pagename_fields(src, dst, args.province_fgb, args.antenne_fgb, args.zonesante_fgb)


if __name__ == "__main__":
    main()
