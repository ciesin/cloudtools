# Default configuration for the FOSS boundary pipeline Makefile.
# Override on the command line (make VERSION=v9_0 all) or by copying
# config.local.mk.example -> config.local.mk (gitignored) for machine-specific
# settings such as PYTHON.

PYTHON ?= python3

DATA_DIR    ?= ../data
INPUT_DIR   ?= $(DATA_DIR)/input
OUTPUT_DIR  ?= $(DATA_DIR)/output
SCRATCH_DIR ?= $(DATA_DIR)/scratch
# Namespaced by PREFIX/VERSION/DATE so switching VERSION between runs can't
# make a stale stamp from one version look like it covers another.
STAMP_DIR   ?= $(SCRATCH_DIR)/.stamps/$(PREFIX)_$(VERSION)_$(DATE)

# Generalised point outputs must land in OUTPUT_DIR itself (not a subdirectory):
# 7_exportGpkg.py's default layer-collection glob is non-recursive.
GEN_DIR ?= $(OUTPUT_DIR)

PREFIX  ?= GRID3_COD
VERSION ?= v8_0
DATE    ?= $(shell date +%Y%m%d)

AIRESANTE_FGB ?= $(INPUT_DIR)/$(PREFIX)_airesante_$(VERSION).fgb
PROVINCE_FGB  ?= $(INPUT_DIR)/$(PREFIX)_province_$(VERSION).fgb
ANTENNE_FGB   ?= $(INPUT_DIR)/$(PREFIX)_antenne_$(VERSION).fgb
ZONESANTE_FGB ?= $(INPUT_DIR)/$(PREFIX)_zonesante_$(VERSION).fgb
POI_FGB       ?= $(INPUT_DIR)/$(PREFIX)_health_facilities_$(VERSION).fgb

MIN_PART_FRACTION ?= 0.01
GEN_SCALES        ?= 10k,50k,100k,250k,500k,750k

GPKG_NAME ?= $(PREFIX)_$(VERSION)_$(DATE).gpkg

# Optional join-stats inputs (make join-stats LEVEL=... STATS=... [FIELD=...])
FIELD ?= pagename_$(LEVEL)
