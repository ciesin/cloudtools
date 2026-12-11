import duckdb
import geopandas as gpd
import pytest

from _helpers import import_script

dissolve = import_script("2_dissolveAdmin.py")
addpn = import_script("1_addPageName.py")


@pytest.fixture
def enriched_fgb(synthetic_airesante_gdf, ancestor_fgb_paths, tmp_path):
    src = tmp_path / "air_raw.fgb"
    synthetic_airesante_gdf.to_file(src, driver="FlatGeobuf", engine="pyogrio")
    dst = tmp_path / "air_enriched.fgb"
    addpn.add_pagename_fields(
        src,
        dst,
        ancestor_fgb_paths["province"],
        ancestor_fgb_paths["antenne"],
        ancestor_fgb_paths["zonesante"],
    )
    return dst


@pytest.fixture
def dissolved_outputs(enriched_fgb, tmp_path):
    con = duckdb.connect()
    con.install_extension("spatial")
    con.load_extension("spatial")
    con.execute(f"CREATE TABLE zones AS SELECT * FROM ST_Read('{enriched_fgb}')")
    available_cols = {r[0] for r in con.execute("DESCRIBE zones").fetchall()}
    available_cols -= {"geom", "OGC_FID", "OBJECTID"}

    out_dir = tmp_path / "dissolved"
    outputs = {}
    for level_cfg in dissolve.LEVELS:
        out_path = out_dir / f"{level_cfg['level']}.fgb"
        dissolve.dissolve_level(con, available_cols, level_cfg, out_path)
        outputs[level_cfg["level"]] = out_path
    con.close()
    return outputs


def test_grid3id_not_in_generic_metadata_fields():
    """grid3id is level-scoped (joined per-level in 1_addPageName.py), so it must
    not be blindly MIN()-aggregated as one ambiguous column across every level."""
    assert "grid3id" not in dissolve.METADATA_FIELDS


def test_each_level_carries_its_own_and_ancestor_grid3ids(dissolved_outputs):
    province = gpd.read_file(dissolved_outputs["province"], engine="pyogrio", ignore_geometry=True)
    assert "grid3id_province" in province.columns
    assert "grid3id_antenne" not in province.columns

    antenne = gpd.read_file(dissolved_outputs["antenne"], engine="pyogrio", ignore_geometry=True)
    assert {"grid3id_province", "grid3id_antenne"} <= set(antenne.columns)
    assert "grid3id_zonesante" not in antenne.columns

    zonesante = gpd.read_file(dissolved_outputs["zonesante"], engine="pyogrio", ignore_geometry=True)
    assert {"grid3id_province", "grid3id_antenne", "grid3id_zonesante"} <= set(zonesante.columns)
    assert "grid3id_airesante" not in zonesante.columns

    airesante = gpd.read_file(dissolved_outputs["airesante"], engine="pyogrio", ignore_geometry=True)
    assert {
        "grid3id_province", "grid3id_antenne", "grid3id_zonesante", "grid3id_airesante",
    } <= set(airesante.columns)


def test_dissolved_grid3id_values_match_their_true_level_source(
    dissolved_outputs, synthetic_ancestor_gdfs
):
    """Regression for the actual bug: province/antenne/zonesante outputs used to
    get an arbitrary airesante-level grid3id via MIN() instead of their real,
    independently-sourced grid3id."""
    province_src = synthetic_ancestor_gdfs["province"].set_index("prov_uid")["grid3id"]
    province_out = gpd.read_file(dissolved_outputs["province"], engine="pyogrio", ignore_geometry=True)
    assert (province_out["prov_uid"].map(province_src) == province_out["grid3id_province"]).all()

    zonesante_src = synthetic_ancestor_gdfs["zonesante"].set_index("zs_uid")["grid3id"]
    zonesante_out = gpd.read_file(dissolved_outputs["zonesante"], engine="pyogrio", ignore_geometry=True)
    assert (zonesante_out["zs_uid"].map(zonesante_src) == zonesante_out["grid3id_zonesante"]).all()


def test_dissolve_cardinality(dissolved_outputs, synthetic_airesante_gdf):
    # 2 provinces, 4 antennes, 8 zonesante, 16 airesante in the synthetic fixture
    assert len(gpd.read_file(dissolved_outputs["province"], engine="pyogrio", ignore_geometry=True)) == 2
    assert len(gpd.read_file(dissolved_outputs["antenne"], engine="pyogrio", ignore_geometry=True)) == 4
    assert len(gpd.read_file(dissolved_outputs["zonesante"], engine="pyogrio", ignore_geometry=True)) == 8
    assert len(gpd.read_file(dissolved_outputs["airesante"], engine="pyogrio", ignore_geometry=True)) == len(
        synthetic_airesante_gdf
    )
