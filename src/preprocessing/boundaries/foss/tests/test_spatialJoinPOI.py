import geopandas as gpd
import pandas as pd
from shapely.geometry import Point, box

from _helpers import import_script

poi_mod = import_script("6_spatialJoinPOI.py")


def test_points_inside_polygons_get_pagename(tmp_path):
    polys = gpd.GeoDataFrame(
        {"pagename_airesante": ["Aire0", "Aire1"]},
        geometry=[box(0, 0, 1, 1), box(2, 2, 3, 3)],
        crs="EPSG:4326",
    )
    pts = gpd.GeoDataFrame(
        {"name": ["inside0", "inside1", "outside"]},
        geometry=[Point(0.5, 0.5), Point(2.5, 2.5), Point(10, 10)],
        crs="EPSG:4326",
    )
    pts_path = tmp_path / "pts.fgb"
    polys_path = tmp_path / "polys.fgb"
    out_path = tmp_path / "out.fgb"
    pts.to_file(pts_path, driver="FlatGeobuf", engine="pyogrio")
    polys.to_file(polys_path, driver="FlatGeobuf", engine="pyogrio")

    poi_mod.spatial_join_poi(pts_path, polys_path, out_path)

    out = gpd.read_file(out_path, engine="pyogrio", ignore_geometry=True)
    by_name = out.set_index("name")["pagename_airesante"]
    assert by_name["inside0"] == "Aire0"
    assert by_name["inside1"] == "Aire1"
    assert pd.isna(by_name["outside"])
    assert len(out) == 3
