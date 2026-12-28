# Default configuration for the FOSS boundary pipeline Makefile.
# Override on the command line (make VERSION=v9_0 all) or by copying
# config.local.mk.example -> config.local.mk (gitignored) for machine-specific
# settings such as PYTHON or RAW_DIR.

PYTHON ?= python3

# Raw input root: GRID3's admin1-split ISO3 deliverable layout — one
# directory per theme, each holding one GPKG per province. No sane default
# across machines/data drops; must be set, e.g.:
#   make RAW_DIR=/mnt/d/.../GRID3_COD_v10/gpkg all
RAW_DIR ?= 

# Theme subdirectory names under RAW_DIR, keyed by this pipeline's internal
# admin-level/POI-theme names (two of these differ from the internal name).
THEME_DIR_province         ?= province
THEME_DIR_antenne           ?= antenne
THEME_DIR_zonesante         ?= health_zones
THEME_DIR_airesante         ?= health_areas
THEME_DIR_health_facilities ?= health_facilities
THEME_DIR_settlement_names  ?= settlement_names

DATA_DIR    ?= ../data
OUTPUT_DIR  ?= $(DATA_DIR)/output
SCRATCH_DIR ?= $(DATA_DIR)/scratch
MERGED_DIR  ?= $(SCRATCH_DIR)/merged
# Namespaced by PREFIX/VERSION/DATE so switching VERSION between runs can't
# make a stale stamp from one version look like it covers another.
STAMP_DIR   ?= $(SCRATCH_DIR)/.stamps/$(PREFIX)_$(VERSION)_$(DATE)

# Generalised point outputs must land in OUTPUT_DIR itself (not a subdirectory):
# 7_exportGpkg.py's default layer-collection glob is non-recursive.
GEN_DIR ?= $(OUTPUT_DIR)

PREFIX  ?= GRID3_COD
VERSION ?= v10
DATE    ?= $(shell date +%Y%m%d)

MIN_PART_FRACTION ?= 0.01
GEN_SCALES        ?= 10k,50k,100k,250k,500k,750k

GPKG_NAME ?= $(PREFIX)_$(VERSION)_$(DATE).gpkg

# x_optimizePageScales.py: page sizes to compute scale_<key> for (keys from
# its own PAGES dict), an optional override of its allowed-scales whitelist
# file (leave empty to use the script's own default/fallback), and the
# safety margin fraction it shrinks the usable frame by before fitting so
# pages don't come out clipped (0.03 = 3%; see the script's own default/docs).
SCALE_PAGES           ?= a2,a0
SCALES_FILE            ?= 
SCALE_MARGIN_FRACTION ?= 0.01

# Optional join-stats inputs (make join-stats LEVEL=... STATS=... [FIELD=...])
FIELD ?= pagename_$(LEVEL)
