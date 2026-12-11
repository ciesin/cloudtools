from pathlib import Path

import geopandas as gpd
import pytest
from shapely.geometry import box


@pytest.fixture
def synthetic_airesante_gdf() -> gpd.GeoDataFrame:
    """
    2 provinces x 2 antennes x 2 zonesante x 2 airesante = 16 rows, matching
    the real airesante schema (see GRID3_COD_airesante_v8_0.fgb). Geometries
    are a 4x4 grid of adjacent unit squares; the pipeline logic under test
    (pagename/grid3id lineage) only depends on attribute columns, not on
    geometry shape.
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
    return gpd.GeoDataFrame(rows, geometry="geometry", crs="EPSG:4326")


@pytest.fixture
def synthetic_ancestor_gdfs(synthetic_airesante_gdf) -> dict[str, gpd.GeoDataFrame]:
    """
    Standalone province/antenne/zonesante source layers, each with its own
    grid3id — mirroring GRID3_COD_{province,antenne,zonesante}_v8_0.fgb, where
    grid3id is scoped to that level only, not shared with the airesante file.
    """
    air = synthetic_airesante_gdf

    province = air[["pays", "iso3", "province", "prov_uid", "geometry"]].drop_duplicates(
        "prov_uid"
    ).reset_index(drop=True)
    province["grid3id"] = "GRID3_PROV_" + province["prov_uid"]

    antenne = air[
        ["pays", "iso3", "province", "prov_uid", "antenne", "geometry"]
    ].drop_duplicates(["prov_uid", "antenne"]).reset_index(drop=True)
    antenne["grid3id"] = "GRID3_ANT_" + antenne["antenne"]

    zonesante = air[
        ["pays", "iso3", "province", "prov_uid", "antenne", "zonesante", "zs_uid", "geometry"]
    ].drop_duplicates("zs_uid").reset_index(drop=True)
    zonesante["grid3id"] = "GRID3_ZS_" + zonesante["zs_uid"]

    return {
        "province": gpd.GeoDataFrame(province, geometry="geometry", crs=air.crs),
        "antenne": gpd.GeoDataFrame(antenne, geometry="geometry", crs=air.crs),
        "zonesante": gpd.GeoDataFrame(zonesante, geometry="geometry", crs=air.crs),
    }


@pytest.fixture
def ancestor_fgb_paths(synthetic_ancestor_gdfs, tmp_path) -> dict[str, Path]:
    paths = {}
    for level, gdf in synthetic_ancestor_gdfs.items():
        path = tmp_path / f"{level}.fgb"
        gdf.to_file(path, driver="FlatGeobuf", engine="pyogrio")
        paths[level] = path
    return paths
