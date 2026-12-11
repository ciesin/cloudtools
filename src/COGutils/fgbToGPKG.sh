#!/usr/bin/env bash
 
  for f in *.fgb; do
    ogr2ogr -f GPKG "${f%.fgb}.gpkg" "$f"
  done