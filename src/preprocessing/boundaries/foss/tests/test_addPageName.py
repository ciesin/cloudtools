import geopandas as gpd
import pytest
from shapely.geometry import box

from _helpers import import_script

addpn = import_script("1_addPageName.py")


def test_clean_pagename_strips_accents_invalid_chars_and_collapses_hyphens():
    assert addpn.clean_pagename("Kôngo Central") == "Kongo-Central"
    assert addpn.clean_pagename('Weird:/Name*?') == "Weird-Name"
    assert addpn.clean_pagename("Multi   space") == "Multi-space"
    assert addpn.clean_pagename("-leading and trailing-") == "leading-and-trailing"


@pytest.mark.parametrize(
    "columns,expected",
    [
        (["province", "prov_uid"], "province"),
        (["province", "antenne"], "antenne"),
        (["province", "antenne", "zonesante"], "zonesante"),
        (["province", "antenne", "zonesante", "airesante"], "airesante"),
        (["province", "zonesante"], "province"),  # antenne missing -> stop at province
    ],
)
def test_detect_own_level(columns, expected):
    assert addpn.detect_own_level(columns) == expected


def test_pagename_fields_are_cumulative_for_finest_level(synthetic_level_gdfs, tmp_path):
    src = tmp_path / "air.fgb"
    dst = tmp_path / "air_out.fgb"
    synthetic_level_gdfs["airesante"].to_file(src, driver="FlatGeobuf", engine="pyogrio")

    addpn.add_pagename_fields(src, dst)

    out = gpd.read_file(dst, engine="pyogrio", ignore_geometry=True)
    row = out[out["airesante"] == "Aire0000"].iloc[0]
    assert row["pagename_province"] == "COD_Province0"
    assert row["pagename_antenne"] == "COD_Province0_Antenne00"
    assert row["pagename_zonesante"] == "COD_Province0_Antenne00_Zone000"
    assert row["pagename_airesante"] == "COD_Province0_Antenne00_Zone000_Aire0000"


def test_pagename_fields_for_coarser_level_only_go_as_deep_as_available(synthetic_level_gdfs, tmp_path):
    """An antenne-level file has no zonesante/airesante columns, so it should
    get pagename_province and pagename_antenne but not the deeper levels."""
    src = tmp_path / "antenne.fgb"
    dst = tmp_path / "antenne_out.fgb"
    synthetic_level_gdfs["antenne"].to_file(src, driver="FlatGeobuf", engine="pyogrio")

    addpn.add_pagename_fields(src, dst)

    out = gpd.read_file(dst, engine="pyogrio", ignore_geometry=True)
    assert "pagename_province" in out.columns
    assert "pagename_antenne" in out.columns
    assert "pagename_zonesante" not in out.columns
    assert "pagename_airesante" not in out.columns
    row = out[out["antenne"] == "Antenne00"].iloc[0]
    assert row["pagename_province"] == "COD_Province0"
    assert row["pagename_antenne"] == "COD_Province0_Antenne00"


def test_grid3id_lineage_joined_correctly_for_finest_level(synthetic_level_gdfs, level_fgb_paths):
    air = synthetic_level_gdfs["airesante"]
    ancestor_fgbs = {
        "province": level_fgb_paths["province"],
        "antenne": level_fgb_paths["antenne"],
        "zonesante": level_fgb_paths["zonesante"],
    }
    enriched = addpn.add_ancestor_grid3ids(air.copy(), "airesante", ancestor_fgbs)

    assert list(enriched["grid3id_airesante"]) == list(air["grid3id"])
    assert (enriched["grid3id_province"] == "GRID3_PROV_" + enriched["prov_uid"]).all()
    assert (enriched["grid3id_antenne"] == "GRID3_ANT_" + enriched["antenne"]).all()
    assert (enriched["grid3id_zonesante"] == "GRID3_ZS_" + enriched["zs_uid"]).all()
    for col in ("grid3id_province", "grid3id_antenne", "grid3id_zonesante"):
        assert enriched[col].notna().all()
    assert "grid3id" not in enriched.columns


def test_grid3id_lineage_for_antenne_level_only_joins_province(synthetic_level_gdfs, level_fgb_paths):
    """An antenne-level file's own grid3id becomes grid3id_antenne; only
    grid3id_province should be joined in (zonesante/airesante don't apply —
    they're descendants, not ancestors, of antenne)."""
    antenne = synthetic_level_gdfs["antenne"]
    ancestor_fgbs = {
        "province": level_fgb_paths["province"],
        "antenne": level_fgb_paths["antenne"],  # irrelevant at own_level=antenne, must be ignored
        "zonesante": level_fgb_paths["zonesante"],  # irrelevant, must be ignored
    }
    enriched = addpn.add_ancestor_grid3ids(antenne.copy(), "antenne", ancestor_fgbs)

    assert list(enriched["grid3id_antenne"]) == list(antenne["grid3id"])
    assert (enriched["grid3id_province"] == "GRID3_PROV_" + enriched["prov_uid"]).all()
    assert "grid3id_zonesante" not in enriched.columns
    assert "grid3id_airesante" not in enriched.columns
    assert "grid3id" not in enriched.columns


def test_grid3id_lineage_skips_unspecified_ancestors(synthetic_level_gdfs):
    air = synthetic_level_gdfs["airesante"]
    enriched = addpn.add_ancestor_grid3ids(air.copy(), "airesante", {})
    assert "grid3id_airesante" in enriched.columns
    assert "grid3id_province" not in enriched.columns
    assert "grid3id_antenne" not in enriched.columns
    assert "grid3id_zonesante" not in enriched.columns


def test_grid3id_lineage_is_many_to_one(synthetic_level_gdfs, level_fgb_paths):
    """Every airesante row within the same ancestor group must resolve to exactly
    one ancestor grid3id — the invariant 2_dissolveAdmin.py relies on when it
    later carries these fields straight through per level."""
    air = synthetic_level_gdfs["airesante"]
    ancestor_fgbs = {
        "province": level_fgb_paths["province"],
        "antenne": level_fgb_paths["antenne"],
        "zonesante": level_fgb_paths["zonesante"],
    }
    enriched = addpn.add_ancestor_grid3ids(air.copy(), "airesante", ancestor_fgbs)
    for group_col, grid_col in [
        ("prov_uid", "grid3id_province"),
        ("antenne", "grid3id_antenne"),
        ("zs_uid", "grid3id_zonesante"),
    ]:
        assert (enriched.groupby(group_col)[grid_col].nunique() == 1).all()


def test_missing_required_columns_raise(tmp_path):
    bad = gpd.GeoDataFrame(
        {"iso3": ["COD"], "geometry": [box(0, 0, 1, 1)]}, geometry="geometry", crs="EPSG:4326"
    )
    src = tmp_path / "bad.fgb"
    bad.to_file(src, driver="FlatGeobuf", engine="pyogrio")
    try:
        addpn.add_pagename_fields(src, tmp_path / "out.fgb")
        assert False, "expected ValueError for missing required columns"
    except ValueError as e:
        assert "Missing required columns" in str(e)
