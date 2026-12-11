import sys

import geopandas as gpd
import pytest
from shapely.geometry import Polygon, box

from _helpers import import_script

orient = import_script("4_pageOrientation.py")


def test_tall_rectangle_is_portrait():
    assert orient.compute_orientation(box(0, 0, 1, 3)) == "PORTRAIT"


def test_wide_rectangle_is_landscape():
    assert orient.compute_orientation(box(0, 0, 3, 1)) == "LANDSCAPE"


def test_empty_geometry_defaults_to_landscape():
    assert orient.compute_orientation(Polygon()) == "LANDSCAPE"


@pytest.mark.parametrize(
    "stem,expected",
    [
        ("GRID3_COD_province_nested_v8_0_pagename_20261211", "pagename_province"),
        ("GRID3_COD_antenne_nested_v8_0_pagename_20261211", "pagename_antenne"),
        ("GRID3_COD_zonesante_nested_v8_0_pagename_20261211", "pagename_zonesante"),
        ("GRID3_COD_airesante_nested_v8_0_pagename_20261211", "pagename_airesante"),
        ("unrelated_file", None),
    ],
)
def test_detect_pagename_field(stem, expected):
    assert orient.detect_pagename_field(stem) == expected


def test_directory_run_skips_companion_lines_files(tmp_path, monkeypatch):
    """Regression: a leftover *_lines.fgb (no pagename_* column, from
    5_extractLines.py) sitting alongside the real nested FGBs must not be
    picked up by the default directory glob."""
    poly = gpd.GeoDataFrame(
        {"pagename_zonesante": ["Z"]}, geometry=[box(0, 0, 1, 1)], crs="EPSG:4326"
    )
    poly.to_file(
        tmp_path / "GRID3_COD_zonesante_nested_v8_0_pagename_20261211.fgb",
        driver="FlatGeobuf", engine="pyogrio",
    )
    lines = gpd.GeoDataFrame(
        {"fid": [0], "admin_level": ["zonesante"]}, geometry=[box(0, 0, 1, 1)], crs="EPSG:4326"
    )
    lines_path = tmp_path / "GRID3_COD_zonesante_nested_v8_0_pagename_20261211_lines.fgb"
    lines.to_file(lines_path, driver="FlatGeobuf", engine="pyogrio")
    lines_mtime_before = lines_path.stat().st_mtime

    monkeypatch.setattr(sys, "argv", ["4_pageOrientation.py", str(tmp_path)])
    orient.main()  # must not raise

    assert lines_path.stat().st_mtime == lines_mtime_before  # untouched
