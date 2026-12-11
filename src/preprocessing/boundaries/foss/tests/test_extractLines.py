import geopandas as gpd
from shapely.geometry import box

from _helpers import import_script

lines_mod = import_script("5_extractLines.py")


def test_extract_lines_keeps_only_fid_level_and_geometry(tmp_path):
    gdf = gpd.GeoDataFrame(
        {"pagename_zonesante": ["A", "B"], "pageNum": [1, 1], "extra": ["x", "y"]},
        geometry=[box(0, 0, 1, 1), box(2, 2, 3, 3)],
        crs="EPSG:4326",
    )
    src = tmp_path / "GRID3_COD_zonesante_nested_v8_0_pagename_20261211.fgb"
    gdf.to_file(src, driver="FlatGeobuf", engine="pyogrio")

    out_path = lines_mod.extract_lines(src)

    assert out_path.name == src.stem + "_lines.fgb"
    out = gpd.read_file(out_path, engine="pyogrio")
    assert list(out.columns) == ["fid", "admin_level", "geometry"]
    assert (out["admin_level"] == "zonesante").all()
    assert len(out) == 2


def test_skips_already_extracted_and_unrecognised_files(tmp_path):
    gdf = gpd.GeoDataFrame({"geometry": [box(0, 0, 1, 1)]}, crs="EPSG:4326")

    already_lines = tmp_path / "GRID3_COD_zonesante_nested_v8_0_pagename_20261211_lines.fgb"
    gdf.to_file(already_lines, driver="FlatGeobuf", engine="pyogrio")
    assert lines_mod.extract_lines(already_lines) is None

    unrecognised = tmp_path / "random_file.fgb"
    gdf.to_file(unrecognised, driver="FlatGeobuf", engine="pyogrio")
    assert lines_mod.extract_lines(unrecognised) is None
