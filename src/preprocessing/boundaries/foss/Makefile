# FOSS boundary pipeline (province -> antenne -> zonesante -> airesante).
#
# Run from this directory (or `make -C src/preprocessing/boundaries/foss <target>`) —
# paths in config.mk are relative to here.
#
#   make all                  full pipeline -> GeoPackage
#   make test                 run the pytest suite
#   make help                 list targets and current config
#   make VERSION=v9_0 all     override config for one invocation
#
# Config lives in config.mk (tracked defaults) and, if present, config.local.mk
# (gitignored — copy config.local.mk.example to start one, e.g. to pin PYTHON).
#
# Steps 2-4 mutate the same 4 nested FGBs in place, so they're tracked with
# marker files under STAMP_DIR rather than the FGBs themselves (standard make
# idiom for scripts that rewrite their own input).

.DELETE_ON_ERROR:
MAKEFLAGS += --no-builtin-rules

include config.mk
-include config.local.mk

NESTED_LEVELS        := province antenne zonesante airesante
NESTED_FGBS          := $(foreach lvl,$(NESTED_LEVELS),$(OUTPUT_DIR)/$(PREFIX)_$(lvl)_nested_$(VERSION)_pagename_$(DATE).fgb)
AIRESANTE_NESTED_FGB := $(OUTPUT_DIR)/$(PREFIX)_airesante_nested_$(VERSION)_pagename_$(DATE).fgb
LINES_FGBS           := $(NESTED_FGBS:.fgb=_lines.fgb)

STEP1_OUT     := $(SCRATCH_DIR)/$(PREFIX)_airesante_$(VERSION)_pagename.fgb
ANCESTOR_FGBS := $(strip $(PROVINCE_FGB) $(ANTENNE_FGB) $(ZONESANTE_FGB))

POI_PAGENAME_FGB := $(OUTPUT_DIR)/$(notdir $(basename $(POI_FGB)))_pagename.fgb
GPKG             := $(OUTPUT_DIR)/$(GPKG_NAME)

PAGINATE_STAMP    := $(STAMP_DIR)/paginate.stamp
ORIENTATION_STAMP := $(STAMP_DIR)/orientation.stamp
GENERALIZE_STAMP  := $(STAMP_DIR)/generalize.stamp

ANCESTOR_FLAGS :=
ifneq ($(strip $(PROVINCE_FGB)),)
ANCESTOR_FLAGS += --province-fgb $(PROVINCE_FGB)
endif
ifneq ($(strip $(ANTENNE_FGB)),)
ANCESTOR_FLAGS += --antenne-fgb $(ANTENNE_FGB)
endif
ifneq ($(strip $(ZONESANTE_FGB)),)
ANCESTOR_FLAGS += --zonesante-fgb $(ZONESANTE_FGB)
endif

.PHONY: all gpkg test clean help join-stats optimize-scales

all: gpkg

help:
	@echo "Targets: all, gpkg, test, clean, join-stats, optimize-scales"
	@echo "Current config:"
	@echo "  PREFIX=$(PREFIX) VERSION=$(VERSION) DATE=$(DATE)"
	@echo "  INPUT_DIR=$(INPUT_DIR)"
	@echo "  OUTPUT_DIR=$(OUTPUT_DIR)"
	@echo "Override on the command line, e.g.: make VERSION=v9_0 all"

# ---- Step 1: pagename_X + grid3id_X enrichment (airesante, intermediate) ----
$(STEP1_OUT): $(AIRESANTE_FGB) $(ANCESTOR_FGBS) | $(SCRATCH_DIR)
	$(PYTHON) 1_addPageName.py $(AIRESANTE_FGB) $@ $(ANCESTOR_FLAGS)

# ---- Step 2: dissolve to 4 nested admin-level FGBs (one recipe, grouped output) ----
$(NESTED_FGBS) &: $(STEP1_OUT) | $(OUTPUT_DIR)
	$(PYTHON) 2_dissolveAdmin.py $(STEP1_OUT) $(OUTPUT_DIR) \
		--prefix $(PREFIX) --version $(VERSION) --date $(DATE) \
		--min-part-fraction $(MIN_PART_FRACTION)

# ---- Step 3: pageNum/pageTotal (in-place; stamp-tracked) ----
$(PAGINATE_STAMP): $(NESTED_FGBS) | $(STAMP_DIR)
	$(PYTHON) 3_paginateParts.py $(OUTPUT_DIR)
	touch $@

# ---- Step 4: pageOrientation (in-place; stamp-tracked) ----
$(ORIENTATION_STAMP): $(PAGINATE_STAMP)
	$(PYTHON) 4_pageOrientation.py $(OUTPUT_DIR)
	touch $@

# ---- Step 5: companion line layer, one real file per admin level ----
$(OUTPUT_DIR)/%_lines.fgb: $(OUTPUT_DIR)/%.fgb | $(ORIENTATION_STAMP)
	$(PYTHON) 5_extractLines.py $<

# ---- Step 6: spatial-join pagename fields onto health facility points ----
# ORIENTATION_STAMP is a real (timestamp-tracked) prerequisite here, not
# order-only: it's the only signal that the boundaries pipeline was
# regenerated, since the stamp is touched after steps 3-4's in-place
# mutations settle, so it never churns on a no-op rerun.
$(POI_PAGENAME_FGB): $(POI_FGB) $(ORIENTATION_STAMP)
	$(PYTHON) 6_spatialJoinPOI.py $(POI_FGB) $(AIRESANTE_NESTED_FGB) $@

# ---- Step 6b: multi-scale point generalisation (stamp-tracked, N output files) ----
$(GENERALIZE_STAMP): $(POI_PAGENAME_FGB) | $(STAMP_DIR)
	$(PYTHON) 6b_generalizePoints.py $(POI_PAGENAME_FGB) $(GEN_DIR) --scales $(GEN_SCALES)
	touch $@

# ---- Step 7: export everything into one GeoPackage ----
gpkg: $(GPKG)
$(GPKG): $(LINES_FGBS) $(ORIENTATION_STAMP) $(POI_PAGENAME_FGB) $(GENERALIZE_STAMP)
	$(PYTHON) 7_exportGpkg.py $(OUTPUT_DIR) $@

$(SCRATCH_DIR) $(OUTPUT_DIR) $(STAMP_DIR):
	mkdir -p $@

# ---- Optional manual steps (not part of `all`) ----

# make join-stats LEVEL=zonesante STATS=path/to/stats.csv [FIELD=pagename_zonesante]
join-stats:
	@test -n "$(STATS)" -a -n "$(LEVEL)" || { \
		echo "Usage: make join-stats LEVEL=<province|antenne|zonesante|airesante> STATS=path/to/stats.csv [FIELD=pagename_<level>]"; \
		exit 1; \
	}
	$(PYTHON) 5_joinStats.py \
		$(OUTPUT_DIR)/$(PREFIX)_$(LEVEL)_nested_$(VERSION)_pagename_$(DATE).fgb \
		$(STATS) $(FIELD)

# x_optimizePageScales.py reads its config (INPUT_PATH, LAYER_NAME, PAGES, ...)
# from the CONFIG section at the top of the script itself — edit it there first.
optimize-scales:
	$(PYTHON) x_optimizePageScales.py

test:
	$(PYTHON) -m pytest tests/ -v

clean:
	rm -rf $(STAMP_DIR)
	rm -f $(STEP1_OUT) $(NESTED_FGBS) $(LINES_FGBS) $(POI_PAGENAME_FGB) $(GPKG)
