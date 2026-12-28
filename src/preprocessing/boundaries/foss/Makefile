# FOSS boundary pipeline (province -> antenne -> zonesante -> airesante).
#
# Run from this directory (or `make -C src/preprocessing/boundaries/foss <target>`) —
# paths in config.mk are relative to here.
#
#   make RAW_DIR=/path/to/gpkg all   full pipeline -> GeoPackage
#   make test                        run the pytest suite
#   make help                        list targets and current config
#
# Config lives in config.mk (tracked defaults) and, if present, config.local.mk
# (gitignored — copy config.local.mk.example to start one, e.g. to pin PYTHON
# or RAW_DIR).
#
# Pipeline shape: RAW_DIR holds GRID3's admin1-split deliverable — one theme
# subdirectory per layer (province/antenne/health_zones/health_areas/
# health_facilities/settlement_names), each with one GPKG per province. For
# each of the 4 admin levels:
#   0_mergeProvinces.py  — merge that level's per-province GPKGs (schema-checked)
#   1_addPageName.py     — add pagename_X (own + ancestors) and grid3id_X lineage
#   2_dissolveAdmin.py   — explode disconnected parts for atlas pagination
#     (no group-by union-dissolve: GRID3's native per-level files are already
#     one feature per admin unit)
# Steps 3-4 then mutate the same 4 "FINAL" FGBs in place, so they're tracked
# with marker files under STAMP_DIR rather than the FGBs themselves (standard
# make idiom for scripts that rewrite their own input). The true final step,
# x_optimizePageScales.py, runs last against the exported GPKG and writes
# scale_X fields into every polygon layer in place (point/line layers are
# skipped automatically by geometry type, so no filtering is needed here).

.DELETE_ON_ERROR:
MAKEFLAGS += --no-builtin-rules

include config.mk
-include config.local.mk

NESTED_LEVELS := province antenne zonesante airesante
POI_THEMES    := health_facilities settlement_names
GEN_THEMES    := health_facilities settlement_names

LINES_FGBS            := $(foreach lvl,$(NESTED_LEVELS),$(OUTPUT_DIR)/$(PREFIX)_$(lvl)_nested_$(VERSION)_pagename_$(DATE)_lines.fgb)
ORIENTATION_STAMP     := $(STAMP_DIR)/orientation.stamp
GENERALIZE_STAMP      := $(STAMP_DIR)/generalize.stamp
OPTIMIZE_SCALES_STAMP := $(STAMP_DIR)/optimize_scales.stamp
GPKG                  := $(OUTPUT_DIR)/$(GPKG_NAME)

ifneq ($(strip $(SCALES_FILE)),)
SCALES_FILE_FLAG := --scales-file $(SCALES_FILE)
endif

.PHONY: all gpkg test clean help join-stats optimize-scales

all: $(OPTIMIZE_SCALES_STAMP)

help:
	@echo "Targets: all, gpkg, test, clean, join-stats, optimize-scales"
	@echo "Current config:"
	@echo "  RAW_DIR=$(RAW_DIR)"
	@echo "  PREFIX=$(PREFIX) VERSION=$(VERSION) DATE=$(DATE)"
	@echo "  OUTPUT_DIR=$(OUTPUT_DIR)"
	@echo "Override on the command line, e.g.: make RAW_DIR=/path/to/gpkg VERSION=v10 all"

define require_raw_dir
	@test -n "$(RAW_DIR)" || { \
		echo "RAW_DIR is required, e.g.: make RAW_DIR=/path/to/gpkg all"; exit 1; \
	}
endef

# ---- Per-admin-level pipeline: merge -> enrich (pagename/grid3id) -> explode ----
define ADMIN_LEVEL_VARS
MERGED_$(1)  := $(MERGED_DIR)/$(PREFIX)_$(1)_$(VERSION)_merged.fgb
ENRICHED_$(1) := $(SCRATCH_DIR)/$(PREFIX)_$(1)_$(VERSION)_pagename.fgb
FINAL_$(1)    := $(OUTPUT_DIR)/$(PREFIX)_$(1)_nested_$(VERSION)_pagename_$(DATE).fgb
endef
$(foreach lvl,$(NESTED_LEVELS),$(eval $(call ADMIN_LEVEL_VARS,$(lvl))))

NESTED_FGBS := $(foreach lvl,$(NESTED_LEVELS),$(FINAL_$(lvl)))

define ADMIN_LEVEL_RULES
$$(MERGED_$(1)): | $$(MERGED_DIR)
	$(require_raw_dir)
	$$(PYTHON) 0_mergeProvinces.py $$(RAW_DIR)/$$(THEME_DIR_$(1)) $$@

$$(ENRICHED_$(1)): $$(MERGED_$(1)) $$(MERGED_province) $$(MERGED_antenne) $$(MERGED_zonesante) | $$(SCRATCH_DIR)
	$$(PYTHON) 1_addPageName.py $$(MERGED_$(1)) $$@ \
		--province-fgb $$(MERGED_province) --antenne-fgb $$(MERGED_antenne) --zonesante-fgb $$(MERGED_zonesante)

$$(FINAL_$(1)): $$(ENRICHED_$(1)) | $$(OUTPUT_DIR)
	$$(PYTHON) 2_dissolveAdmin.py $$(ENRICHED_$(1)) $$@ --min-part-fraction $$(MIN_PART_FRACTION)
endef
$(foreach lvl,$(NESTED_LEVELS),$(eval $(call ADMIN_LEVEL_RULES,$(lvl))))

# ---- Steps 3-4: pageNum/pageTotal + pageOrientation (in-place; one combined
# stamp). Both scripts rewrite the same 4 NESTED_FGBS in place; if tracked as
# two separate stamps, step 4's rewrite bumps those files' mtime past step
# 3's stamp, making it look stale forever after on every subsequent `make`
# invocation even with nothing to rebuild. One stamp touched after both
# scripts finish avoids that ping-pong — nothing mutates NESTED_FGBS again
# after this point.
$(ORIENTATION_STAMP): $(NESTED_FGBS) | $(STAMP_DIR)
	$(PYTHON) 3_paginateParts.py $(OUTPUT_DIR)
	$(PYTHON) 4_pageOrientation.py $(OUTPUT_DIR)
	touch $@

# ---- Step 5: companion line layer, one real file per admin level ----
$(OUTPUT_DIR)/%_lines.fgb: $(OUTPUT_DIR)/%.fgb | $(ORIENTATION_STAMP)
	$(PYTHON) 5_extractLines.py $<

# ---- POI themes: merge -> spatial-join pagename/grid3id onto points ----
define POI_THEME_VARS
MERGED_$(1) := $(MERGED_DIR)/$(PREFIX)_$(1)_$(VERSION)_merged.fgb
JOINED_$(1) := $(OUTPUT_DIR)/$(PREFIX)_$(1)_$(VERSION)_pagename.fgb
endef
$(foreach poi,$(POI_THEMES),$(eval $(call POI_THEME_VARS,$(poi))))

define POI_THEME_RULES
$$(MERGED_$(1)): | $$(MERGED_DIR)
	$(require_raw_dir)
	$$(PYTHON) 0_mergeProvinces.py $$(RAW_DIR)/$$(THEME_DIR_$(1)) $$@

$$(JOINED_$(1)): $$(MERGED_$(1)) $$(FINAL_airesante)
	$$(PYTHON) 6_spatialJoinPOI.py $$(MERGED_$(1)) $$(FINAL_airesante) $$@
endef
$(foreach poi,$(POI_THEMES),$(eval $(call POI_THEME_RULES,$(poi))))

JOINED_POIS := $(foreach poi,$(POI_THEMES),$(JOINED_$(poi)))

# ---- Step 6b: multi-scale point generalisation, same scale levels for
# every theme in GEN_THEMES ----
GENERALIZE_INPUTS := $(foreach poi,$(GEN_THEMES),$(JOINED_$(poi)))

$(GENERALIZE_STAMP): $(GENERALIZE_INPUTS) | $(STAMP_DIR)
	$(foreach poi,$(GEN_THEMES),$(PYTHON) 6b_generalizePoints.py $(JOINED_$(poi)) $(GEN_DIR) --scales $(GEN_SCALES);)
	touch $@

# ---- Step 7: export everything into one GeoPackage ----
gpkg: $(GPKG)
$(GPKG): $(LINES_FGBS) $(ORIENTATION_STAMP) $(JOINED_POIS) $(GENERALIZE_STAMP)
	$(PYTHON) 7_exportGpkg.py $(OUTPUT_DIR) $@

# ---- Step 8 (final): per-feature best-fit map scales, every polygon layer ----
# Resolve which scales whitelist is actually in effect (SCALES_FILE override,
# else the script's own default beside itself) and track it as a real
# prerequisite via wildcard — it's optional (the script falls back to a
# hardcoded list if absent), so wildcard contributes nothing if it's missing
# rather than erroring like a hard prerequisite would.
SCALES_FILE_RESOLVED := $(or $(SCALES_FILE),grid3_scales.txt)
$(OPTIMIZE_SCALES_STAMP): $(GPKG) $(wildcard $(SCALES_FILE_RESOLVED)) | $(STAMP_DIR)
	$(PYTHON) x_optimizePageScales.py $(GPKG) --pages-to-calc $(SCALE_PAGES) $(SCALES_FILE_FLAG) \
		--margin-fraction $(SCALE_MARGIN_FRACTION)
	touch $@

optimize-scales: $(OPTIMIZE_SCALES_STAMP)

$(MERGED_DIR) $(SCRATCH_DIR) $(OUTPUT_DIR) $(STAMP_DIR):
	mkdir -p $@

# ---- Optional manual step (not part of `all`) ----

# make join-stats LEVEL=zonesante STATS=path/to/stats.csv [FIELD=pagename_zonesante]
join-stats:
	@test -n "$(STATS)" -a -n "$(LEVEL)" || { \
		echo "Usage: make join-stats LEVEL=<province|antenne|zonesante|airesante> STATS=path/to/stats.csv [FIELD=pagename_<level>]"; \
		exit 1; \
	}
	$(PYTHON) 5_joinStats.py \
		$(OUTPUT_DIR)/$(PREFIX)_$(LEVEL)_nested_$(VERSION)_pagename_$(DATE).fgb \
		$(STATS) $(FIELD)

test:
	$(PYTHON) -m pytest tests/ -v

clean:
	rm -rf $(STAMP_DIR) $(MERGED_DIR)
	rm -f $(NESTED_FGBS) $(LINES_FGBS) $(JOINED_POIS) $(GPKG)
	rm -f $(foreach lvl,$(NESTED_LEVELS),$(ENRICHED_$(lvl)))
