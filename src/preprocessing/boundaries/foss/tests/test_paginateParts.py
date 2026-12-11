import sys

import geopandas as gpd
import pytest
from shapely.geometry import box

from _helpers import import_script

paginate = import_script("3_paginateParts.py")


@pytest.mark.parametrize(
    "stem,expected",
    [
        ("GRID3_COD_zonesante_nested_v8_0_pagename_20261211", "pagename_zonesante"),
        ("no_level_here", None),
    ],
)
def test_detect_pagename_field(stem, expected):
    assert paginate.detect_pagename_field(stem) == expected


def test_paginate_fgb_ranks_parts_largest_first(tmp_path):
    gdf = gpd.GeoDataFrame(
        {
            "pagename_zonesante": ["Z", "Z", "Z", "OTHER"],
            "Shape__Area": [1.0, 9.0, 4.0, 2.0],
        },
        geometry=[
            box(0, 0, 1, 1),
            box(10, 10, 13, 13),
            box(20, 20, 22, 22),
            box(30, 30, 32, 32),
        ],
        crs="EPSG:4326",
    )
    path = tmp_path / "GRID3_COD_zonesante_nested_v8_0_pagename_20261211.fgb"
    gdf.to_file(path, driver="FlatGeobuf", engine="pyogrio")

    paginate.paginate_fgb(path)

    out = gpd.read_file(path, engine="pyogrio", ignore_geometry=True)
    z = out[out["pagename_zonesante"] == "Z"].sort_values("Shape__Area", ascending=False)
    assert list(z["pageNum"]) == [1, 2, 3]
    assert (z["pageTotal"] == 3).all()
    other = out[out["pagename_zonesante"] == "OTHER"]
    assert list(other["pageNum"]) == [1]
    assert list(other["pageTotal"]) == [1]


def test_directory_run_skips_companion_lines_files(tmp_path, monkeypatch):
    """Regression: a leftover *_lines.fgb (no pagename_* column, from
    5_extractLines.py) sitting alongside the real nested FGBs must not be
    picked up by the default directory glob and crash the run."""
    poly = gpd.GeoDataFrame(
        {"pagename_zonesante": ["Z"], "Shape__Area": [1.0]},
        geometry=[box(0, 0, 1, 1)],
        crs="EPSG:4326",
    )
    poly.to_file(
        tmp_path / "GRID3_COD_zonesante_nested_v8_0_pagename_20261211.fgb",
        driver="FlatGeobuf", engine="pyogrio",
    )
    lines = gpd.GeoDataFrame(
        {"fid": [0], "admin_level": ["zonesante"]},
        geometry=[box(0, 0, 1, 1)],
        crs="EPSG:4326",
    )
    lines_path = tmp_path / "GRID3_COD_zonesante_nested_v8_0_pagename_20261211_lines.fgb"
    lines.to_file(lines_path, driver="FlatGeobuf", engine="pyogrio")
    lines_mtime_before = lines_path.stat().st_mtime

    monkeypatch.setattr(sys, "argv", ["3_paginateParts.py", str(tmp_path)])
    paginate.main()  # must not raise

    assert lines_path.stat().st_mtime == lines_mtime_before  # untouched
