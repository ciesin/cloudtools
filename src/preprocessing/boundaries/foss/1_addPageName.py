#!/usr/bin/env python3
"""
Add pagename_X and grid3id_X fields to an airesante-level FlatGeobuf.

Input FGB must contain: iso3, province, antenne, zonesante, airesante, prov_uid,
zs_uid, grid3id
Output: FGB with four new pagename_* columns:
  pagename_province   = clean(iso3_province)
  pagename_antenne    = clean(iso3_province_antenne)
  pagename_zonesante  = clean(iso3_province_antenne_zonesante)
  pagename_airesante  = clean(iso3_province_antenne_zonesante_airesante)

"clean" = NFD transliteration + space→hyphen + strip invalid chars + collapse hyphens

Each admin level in GRID3 (province/antenne/zonesante/airesante) has its own
grid3id in its own source FGB, scoped to that level only — the airesante file
carries only its own grid3id natively. Since airesante -> zonesante -> antenne
-> province is many-to-one going up, each airesante row can be safely joined to
its ancestors' grid3id without fan-out. Pass --province-fgb/--antenne-fgb/
--zonesante-fgb to join those in, producing:
  grid3id_province  (joined via prov_uid)
  grid3id_antenne   (joined via prov_uid + antenne; antenne has no uid field of
                      its own in GRID3, so this is its only unique identifier)
  grid3id_zonesante (joined via zs_uid)
  grid3id_airesante (own grid3id, renamed for consistency)
Any ancestor FGB left unspecified is skipped (its grid3id_X column is simply
omitted — downstream steps already tolerate missing columns).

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


def add_ancestor_grid3ids(
    gdf: gpd.GeoDataFrame,
    province_fgb: Path | None,
    antenne_fgb: Path | None,
    zonesante_fgb: Path | None,
) -> gpd.GeoDataFrame:
    gdf = gdf.rename(columns={"grid3id": "grid3id_airesante"})

    if zonesante_fgb is not None:
        zs = gpd.read_file(
            zonesante_fgb, engine="pyogrio", columns=["zs_uid", "grid3id"], ignore_geometry=True
        )
        zs = zs.rename(columns={"grid3id": "grid3id_zonesante"}).drop_duplicates("zs_uid")
        gdf = gdf.merge(zs, on="zs_uid", how="left")
        unmatched = gdf["grid3id_zonesante"].isna().sum()
        print(f"  grid3id_zonesante: joined via zs_uid ({unmatched} unmatched)", flush=True)

    if antenne_fgb is not None:
        ant = gpd.read_file(
            antenne_fgb, engine="pyogrio", columns=["prov_uid", "antenne", "grid3id"],
            ignore_geometry=True,
        )
        ant = ant.rename(columns={"grid3id": "grid3id_antenne"}).drop_duplicates(["prov_uid", "antenne"])
        gdf = gdf.merge(ant, on=["prov_uid", "antenne"], how="left")
        unmatched = gdf["grid3id_antenne"].isna().sum()
        print(f"  grid3id_antenne: joined via prov_uid+antenne ({unmatched} unmatched)", flush=True)

    if province_fgb is not None:
        prov = gpd.read_file(
            province_fgb, engine="pyogrio", columns=["prov_uid", "grid3id"], ignore_geometry=True
        )
        prov = prov.rename(columns={"grid3id": "grid3id_province"}).drop_duplicates("prov_uid")
        gdf = gdf.merge(prov, on="prov_uid", how="left")
        unmatched = gdf["grid3id_province"].isna().sum()
        print(f"  grid3id_province: joined via prov_uid ({unmatched} unmatched)", flush=True)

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

    required = ["iso3", "prov_uid", "zs_uid", "grid3id"] + ADMIN_LEVELS
    missing = [c for c in required if c not in gdf.columns]
    if missing:
        raise ValueError(f"Missing required columns: {missing}")

    print("Computing pagename fields...", flush=True)
    for i, level in enumerate(ADMIN_LEVELS):
        parts = ["iso3"] + ADMIN_LEVELS[: i + 1]
        raw = gdf[parts].apply(lambda row: "_".join(str(v) for v in row), axis=1)
        gdf[f"pagename_{level}"] = raw.map(clean_pagename)
        print(f"  pagename_{level}: e.g. {gdf[f'pagename_{level}'].iloc[0]!r}", flush=True)

    print("Computing grid3id fields...", flush=True)
    gdf = add_ancestor_grid3ids(gdf, province_fgb, antenne_fgb, zonesante_fgb)

    print(f"Writing {dst.name}...", flush=True)
    t = time.time()
    gdf.to_file(dst, driver="FlatGeobuf", engine="pyogrio")
    print(f"  {len(gdf):,} features written ({fmt(t)})", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Add pagename_X and grid3id_X fields to an airesante FGB.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("input", help="Input airesante FGB")
    parser.add_argument("output", nargs="?", default=None,
                        help="Output FGB (default: overwrite input)")
    parser.add_argument("--province-fgb", type=Path, default=None,
                        help="Province-level source FGB; adds grid3id_province via prov_uid")
    parser.add_argument("--antenne-fgb", type=Path, default=None,
                        help="Antenne-level source FGB; adds grid3id_antenne via prov_uid+antenne")
    parser.add_argument("--zonesante-fgb", type=Path, default=None,
                        help="Zonesante-level source FGB; adds grid3id_zonesante via zs_uid")
    args = parser.parse_args()

    src = Path(args.input)
    dst = Path(args.output) if args.output else src
    add_pagename_fields(src, dst, args.province_fgb, args.antenne_fgb, args.zonesante_fgb)


if __name__ == "__main__":
    main()
