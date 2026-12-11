from pathlib import Path

import geopandas as gpd
import pytest
from shapely.geometry import box


@pytest.fixture
def synthetic_level_gdfs() -> dict[str, gpd.GeoDataFrame]:
    """
    Native per-level admin GeoDataFrames mirroring GRID3's post-
    0_mergeProvinces.py shape: each level's file carries only its own level's
    columns (no deeper descendant columns), plus its own level-scoped
    grid3id — e.g. the antenne file has no zonesante/airesante columns at
    all, matching the real GRID3_COD_<province>_antenne_v10_0.gpkg schema.
    Hierarchy: 2 provinces x 2 antennes x 2 zonesante x 2 airesante.
    """
    rows = []
    cell = 0
    for p in range(2):
        for a in range(2):
            for z in range(2):
                for s in range(2):
                    col, row = cell % 4, cell // 4
                    rows.append(
                        {
                            "pays": "Democratic Republic of the Congo",
                            "iso3": "COD",
                            "province": f"Province{p}",
                            "prov_uid": f"PUID{p}",
                            "antenne": f"Antenne{p}{a}",
                            "zonesante": f"Zone{p}{a}{z}",
                            "zs_uid": f"ZSUID{p}{a}{z}",
                            "airesante": f"Aire{p}{a}{z}{s}",
                            "as_uid": f"ASUID{p}{a}{z}{s}",
                            "asnom_alt": None,
                            "date": "2026-01-01",
                            "source_acronym": "TEST",
                            "sourceid": f"SRC{cell}",
                            "edit_par": "tester",
                            "grid3id": f"GRID3_AIRE_{cell:04d}",
                            "geometry": box(col, row, col + 1, row + 1),
                        }
                    )
                    cell += 1
    air = gpd.GeoDataFrame(rows, geometry="geometry", crs="EPSG:4326")

    province_cols = ["pays", "iso3", "province", "prov_uid", "date", "source_acronym", "sourceid", "edit_par", "geometry"]
    province = air[province_cols].drop_duplicates("prov_uid").reset_index(drop=True)
    province["grid3id"] = "GRID3_PROV_" + province["prov_uid"]

    antenne_cols = ["pays", "iso3", "province", "prov_uid", "antenne", "date", "source_acronym", "sourceid", "edit_par", "geometry"]
    antenne = air[antenne_cols].drop_duplicates(["prov_uid", "antenne"]).reset_index(drop=True)
    antenne["grid3id"] = "GRID3_ANT_" + antenne["antenne"]

    zonesante_cols = ["pays", "iso3", "province", "prov_uid", "antenne", "zonesante", "zs_uid", "date", "edit_par", "source_acronym", "sourceid", "geometry"]
    zonesante = air[zonesante_cols].drop_duplicates("zs_uid").reset_index(drop=True)
    zonesante["grid3id"] = "GRID3_ZS_" + zonesante["zs_uid"]

    return {
        "province": gpd.GeoDataFrame(province, geometry="geometry", crs=air.crs),
        "antenne": gpd.GeoDataFrame(antenne, geometry="geometry", crs=air.crs),
        "zonesante": gpd.GeoDataFrame(zonesante, geometry="geometry", crs=air.crs),
        "airesante": air,
    }


@pytest.fixture
def level_fgb_paths(synthetic_level_gdfs, tmp_path) -> dict[str, Path]:
    paths = {}
    for level, gdf in synthetic_level_gdfs.items():
        path = tmp_path / f"{level}.fgb"
        gdf.to_file(path, driver="FlatGeobuf", engine="pyogrio")
        paths[level] = path
    return paths
