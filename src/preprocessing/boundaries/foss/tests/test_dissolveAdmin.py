import geopandas as gpd
from shapely.geometry import MultiPolygon, box

from _helpers import import_script

explode_mod = import_script("2_dissolveAdmin.py")


def test_single_polygon_passes_through_unchanged():
    gdf = gpd.GeoDataFrame({"name": ["A"]}, geometry=[box(0, 0, 1, 1)], crs="EPSG:4326")
    out = explode_mod.smart_explode(gdf)
    assert len(out) == 1
    assert out.iloc[0].geometry.equals(box(0, 0, 1, 1))


def test_large_disconnected_parts_both_kept_as_separate_rows():
    multi = MultiPolygon([box(0, 0, 10, 10), box(100, 100, 109, 109)])  # both large, similar size
    gdf = gpd.GeoDataFrame({"name": ["A"]}, geometry=[multi], crs="EPSG:4326")
    out = explode_mod.smart_explode(gdf, min_part_fraction=0.01)
    assert len(out) == 2
    assert (out["name"] == "A").all()


def test_tiny_disconnected_part_absorbed_into_nearest_large_part():
    large = box(0, 0, 10, 10)
    tiny = box(10.001, 0, 10.051, 0.05)  # area 0.0025 << 1% of large's area (100)
    multi = MultiPolygon([large, tiny])
    gdf = gpd.GeoDataFrame({"name": ["A"]}, geometry=[multi], crs="EPSG:4326")
    out = explode_mod.smart_explode(gdf, min_part_fraction=0.01)
    assert len(out) == 1  # tiny part absorbed, not its own atlas page
    assert out.iloc[0].geometry.area > large.area  # union of large + tiny


def test_empty_geometry_dropped():
    geoms = gpd.GeoSeries([box(0, 0, 1, 1), None], crs="EPSG:4326")
    gdf = gpd.GeoDataFrame({"name": ["A", "B"]}, geometry=geoms)
    out = explode_mod.smart_explode(gdf)
    assert len(out) == 1
    assert list(out["name"]) == ["A"]


def test_explode_admin_recomputes_shape_fields_and_preserves_attributes(tmp_path):
    gdf = gpd.GeoDataFrame(
        {"pagename_zonesante": ["Z1"], "grid3id_zonesante": ["GZ1"]},
        geometry=[box(0, 0, 2, 3)],
        crs="EPSG:4326",
    )
    src = tmp_path / "in.fgb"
    dst = tmp_path / "out.fgb"
    gdf.to_file(src, driver="FlatGeobuf", engine="pyogrio")

    n = explode_mod.explode_admin(src, dst, min_part_fraction=0.01)

    assert n == 1
    out = gpd.read_file(dst, engine="pyogrio")
    assert out.iloc[0]["pagename_zonesante"] == "Z1"
    assert out.iloc[0]["grid3id_zonesante"] == "GZ1"
    assert out.iloc[0]["Shape__Area"] == 6.0
    assert out.iloc[0]["Shape__Length"] == 10.0
