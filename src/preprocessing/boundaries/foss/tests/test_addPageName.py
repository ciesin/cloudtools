import geopandas as gpd

from shapely.geometry import box

from _helpers import import_script

addpn = import_script("1_addPageName.py")


def test_clean_pagename_strips_accents_invalid_chars_and_collapses_hyphens():
    assert addpn.clean_pagename("Kôngo Central") == "Kongo-Central"
    assert addpn.clean_pagename('Weird:/Name*?') == "Weird-Name"
    assert addpn.clean_pagename("Multi   space") == "Multi-space"
    assert addpn.clean_pagename("-leading and trailing-") == "leading-and-trailing"


def test_pagename_fields_are_cumulative(synthetic_airesante_gdf, tmp_path):
    src = tmp_path / "air.fgb"
    dst = tmp_path / "air_out.fgb"
    synthetic_airesante_gdf.to_file(src, driver="FlatGeobuf", engine="pyogrio")

    addpn.add_pagename_fields(src, dst)

    out = gpd.read_file(dst, engine="pyogrio", ignore_geometry=True)
    # FlatGeobuf reorders features on write (spatial index), so select by key
    # rather than assuming row order survives the round-trip.
    row = out[out["airesante"] == "Aire0000"].iloc[0]
    assert row["pagename_province"] == "COD_Province0"
    assert row["pagename_antenne"] == "COD_Province0_Antenne00"
    assert row["pagename_zonesante"] == "COD_Province0_Antenne00_Zone000"
    assert row["pagename_airesante"] == "COD_Province0_Antenne00_Zone000_Aire0000"


def test_grid3id_lineage_joined_correctly(synthetic_airesante_gdf, ancestor_fgb_paths):
    air = synthetic_airesante_gdf
    enriched = addpn.add_ancestor_grid3ids(
        air.copy(),
        ancestor_fgb_paths["province"],
        ancestor_fgb_paths["antenne"],
        ancestor_fgb_paths["zonesante"],
    )

    assert list(enriched["grid3id_airesante"]) == list(air["grid3id"])
    assert (enriched["grid3id_province"] == "GRID3_PROV_" + enriched["prov_uid"]).all()
    assert (enriched["grid3id_antenne"] == "GRID3_ANT_" + enriched["antenne"]).all()
    assert (enriched["grid3id_zonesante"] == "GRID3_ZS_" + enriched["zs_uid"]).all()
    for col in ("grid3id_province", "grid3id_antenne", "grid3id_zonesante"):
        assert enriched[col].notna().all()
    assert "grid3id" not in enriched.columns


def test_grid3id_lineage_skips_unspecified_ancestors(synthetic_airesante_gdf):
    enriched = addpn.add_ancestor_grid3ids(synthetic_airesante_gdf.copy(), None, None, None)
    assert "grid3id_airesante" in enriched.columns
    assert "grid3id_province" not in enriched.columns
    assert "grid3id_antenne" not in enriched.columns
    assert "grid3id_zonesante" not in enriched.columns


def test_grid3id_lineage_is_many_to_one(synthetic_airesante_gdf, ancestor_fgb_paths):
    """Every airesante row within the same ancestor group must resolve to exactly
    one ancestor grid3id — the invariant 2_dissolveAdmin.py's MIN() aggregation
    across dissolve groups relies on."""
    enriched = addpn.add_ancestor_grid3ids(
        synthetic_airesante_gdf.copy(),
        ancestor_fgb_paths["province"],
        ancestor_fgb_paths["antenne"],
        ancestor_fgb_paths["zonesante"],
    )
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
