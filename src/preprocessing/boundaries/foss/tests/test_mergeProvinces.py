import geopandas as gpd
import pytest
from shapely.geometry import box

from _helpers import import_script

merge_mod = import_script("0_mergeProvinces.py")


def _write_gpkg(path, fields, crs="EPSG:4326"):
    gdf = gpd.GeoDataFrame({**fields}, geometry=[box(0, 0, 1, 1)], crs=crs)
    gdf.to_file(path, driver="GPKG", engine="pyogrio")


def test_merge_concatenates_all_province_files(tmp_path):
    theme_dir = tmp_path / "province"
    theme_dir.mkdir()
    _write_gpkg(theme_dir / "GRID3_COD_Ituri_province_v10_0.gpkg", {"province": ["Ituri"], "prov_uid": ["P1"]})
    _write_gpkg(theme_dir / "GRID3_COD_Kwilu_province_v10_0.gpkg", {"province": ["Kwilu"], "prov_uid": ["P2"]})

    out = tmp_path / "merged.fgb"
    merge_mod.merge_theme(theme_dir, out, "*.gpkg")

    result = gpd.read_file(out, engine="pyogrio", ignore_geometry=True)
    assert len(result) == 2
    assert set(result["province"]) == {"Ituri", "Kwilu"}


def test_merge_raises_on_field_mismatch(tmp_path):
    theme_dir = tmp_path / "province"
    theme_dir.mkdir()
    _write_gpkg(theme_dir / "a.gpkg", {"province": ["A"], "prov_uid": ["P1"]})
    _write_gpkg(theme_dir / "b.gpkg", {"province": ["B"], "prov_uid": ["P2"], "extra_field": ["x"]})

    with pytest.raises(ValueError, match="Schema mismatch"):
        merge_mod.merge_theme(theme_dir, tmp_path / "out.fgb", "*.gpkg")


def test_merge_raises_on_crs_mismatch(tmp_path):
    theme_dir = tmp_path / "province"
    theme_dir.mkdir()
    _write_gpkg(theme_dir / "a.gpkg", {"province": ["A"]}, crs="EPSG:4326")
    _write_gpkg(theme_dir / "b.gpkg", {"province": ["B"]}, crs="EPSG:3857")

    with pytest.raises(ValueError, match="Schema mismatch"):
        merge_mod.merge_theme(theme_dir, tmp_path / "out.fgb", "*.gpkg")


def test_merge_raises_on_no_matching_files(tmp_path):
    theme_dir = tmp_path / "empty_theme"
    theme_dir.mkdir()
    with pytest.raises(ValueError, match="No files matching"):
        merge_mod.merge_theme(theme_dir, tmp_path / "out.fgb", "*.gpkg")
