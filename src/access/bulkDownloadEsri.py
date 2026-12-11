#!/usr/bin/env python3
"""
Bulk-download every feature/map service listed in an Esri REST services
index (the JSON returned by <root>/rest/services?f=pjson, e.g.
resources/grid3_rest.json) using ezesri's `bulk-fetch` command.

Each service is exported to its own subdirectory under the output
directory, named after the service, with one file per layer.

Two parallelism knobs, both forwarded to ezesri:
  --workers        how many services are fetched concurrently (this script)
  --layer-workers  how many layers ezesri fetches concurrently per service
                    (ezesri's own `--workers`)
--rate is a per-subprocess requests/second cap, so the effective ceiling
across the whole run is roughly `workers * rate`. Start low against a
shared public server.

Requires: ezesri on PATH (pip install ezesri)

Usage:
  python bulkDownloadEsri.py resources/grid3_rest.json out_dir/
  python bulkDownloadEsri.py resources/grid3_rest.json out_dir/ --format geoparquet --workers 6
  python bulkDownloadEsri.py resources/grid3_rest.json out_dir/ --rate 2 --skip-existing
  python bulkDownloadEsri.py resources/grid3_rest.json out_dir/ --name-filter "^GRID3_COD"
  python bulkDownloadEsri.py resources/grid3_rest.json out_dir/ --dry-run
"""

import argparse
import json
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

FORMAT_CHOICES = ["geojson", "shapefile", "csv", "gdb", "gpkg", "geoparquet", "parquet", "ndjson"]


def fmt_duration(s: float) -> str:
    return f"{s/60:.1f}m" if s >= 60 else f"{s:.1f}s"


def fmt(t0: float) -> str:
    return fmt_duration(time.time() - t0)


def load_services(index_path: Path, service_type: str, name_filter: str | None) -> list[dict]:
    data = json.loads(index_path.read_text())
    services = data.get("services", [])

    if service_type != "all":
        services = [s for s in services if s.get("type") == service_type]

    if name_filter:
        pattern = re.compile(name_filter)
        services = [s for s in services if pattern.search(s["name"])]

    return services


def run_one(ezesri_bin: str, service: dict, out_dir: Path, output_format: str,
            layer_workers: int, rate: float, log_dir: Path) -> tuple[str, bool, float, str]:
    name = service["name"]
    out_subdir = out_dir / name.replace("/", "_")
    log_path = log_dir / f"{name}.log"

    cmd = [
        ezesri_bin, "bulk-fetch", service["url"], str(out_subdir),
        "--format", output_format,
        "--workers", str(layer_workers),
    ]
    if rate > 0:
        cmd += ["--rate", str(rate)]

    t0 = time.time()
    result = subprocess.run(cmd, capture_output=True, text=True)
    elapsed = time.time() - t0

    log_path.write_text(
        f"$ {' '.join(cmd)}\n\n--- stdout ---\n{result.stdout}\n--- stderr ---\n{result.stderr}\n"
    )

    # ezesri's bulk-fetch catches per-layer errors internally and still exits 0,
    # so a clean returncode alone doesn't mean every layer succeeded.
    layer_failures = result.stdout.count("Failed to process layer")

    wrote_files = out_subdir.exists() and any(out_subdir.iterdir())

    if result.returncode != 0:
        ok, detail = False, f"exit {result.returncode}, see {log_path}"
    elif layer_failures:
        ok, detail = False, f"{layer_failures} layer(s) failed, see {log_path}"
    elif not wrote_files:
        ok, detail = False, f"no output written (bad URL / no layers?), see {log_path}"
    else:
        ok, detail = True, ""

    return name, ok, elapsed, detail


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Bulk-download all services in an Esri REST index via ezesri.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("index", type=Path, help="Path to the services index JSON (?f=pjson).")
    parser.add_argument("output_dir", type=Path, help="Directory to write per-service subdirectories into.")
    parser.add_argument("--format", default="geoparquet", choices=FORMAT_CHOICES, help="Output format (default: geoparquet).")
    parser.add_argument("--workers", type=int, default=4, help="Services to fetch concurrently (default: 4).")
    parser.add_argument("--layer-workers", type=int, default=1, help="ezesri's own per-service layer parallelism (default: 1).")
    parser.add_argument("--rate", type=float, default=0.0, help="Per-subprocess requests/second cap, 0 to disable (default: 0).")
    parser.add_argument("--service-type", default="FeatureServer", help="Filter by service 'type' field, or 'all' (default: FeatureServer).")
    parser.add_argument("--name-filter", help="Regex to filter service names.")
    parser.add_argument("--skip-existing", action="store_true", help="Skip services whose output subdirectory already exists and is non-empty.")
    parser.add_argument("--dry-run", action="store_true", help="List what would be fetched without running ezesri.")
    parser.add_argument("--ezesri-bin", default="ezesri", help="Path to the ezesri executable (default: 'ezesri' on PATH).")
    args = parser.parse_args()

    if args.workers < 1 or args.layer_workers < 1:
        parser.error("--workers and --layer-workers must be >= 1")

    if not args.dry_run and shutil.which(args.ezesri_bin) is None:
        print(f"Error: '{args.ezesri_bin}' not found on PATH. Install it with: pip install ezesri", file=sys.stderr)
        return 1

    services = load_services(args.index, args.service_type, args.name_filter)
    if not services:
        print("No services matched the given filters.", file=sys.stderr)
        return 1

    if args.skip_existing:
        remaining = []
        for s in services:
            out_subdir = args.output_dir / s["name"].replace("/", "_")
            if out_subdir.exists() and any(out_subdir.iterdir()):
                print(f"  skipping {s['name']} (already exists)", flush=True)
            else:
                remaining.append(s)
        services = remaining

    print(f"{len(services)} service(s) to fetch, format={args.format}, "
          f"workers={args.workers}, layer-workers={args.layer_workers}, "
          f"rate={args.rate or 'unlimited'}", flush=True)

    if args.dry_run:
        for s in services:
            out_subdir = args.output_dir / s["name"].replace("/", "_")
            print(f"  {s['name']} -> {out_subdir}  ({s['url']})")
        return 0

    args.output_dir.mkdir(parents=True, exist_ok=True)
    log_dir = args.output_dir / "_logs"
    log_dir.mkdir(exist_ok=True)

    t0 = time.time()
    failures: list[tuple[str, str]] = []
    completed = 0

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {
            pool.submit(run_one, args.ezesri_bin, s, args.output_dir, args.format,
                        args.layer_workers, args.rate, log_dir): s
            for s in services
        }
        try:
            for future in as_completed(futures):
                name, ok, elapsed, detail = future.result()
                completed += 1
                status = "OK" if ok else f"FAILED ({detail})"
                print(f"[{completed}/{len(services)}] {name} ... {status} ({fmt_duration(elapsed)})", flush=True)
                if not ok:
                    failures.append((name, detail))
        except KeyboardInterrupt:
            print("\nInterrupted, cancelling pending work...", flush=True)
            for future in futures:
                future.cancel()
            pool.shutdown(wait=False, cancel_futures=True)
            return 130

    print(f"\nDone in {fmt(t0)}: {len(services) - len(failures)} ok, {len(failures)} failed.")

    if failures:
        manifest = args.output_dir / "failures.json"
        manifest.write_text(json.dumps(
            [{"name": n, "detail": d} for n, d in failures], indent=2
        ))
        print(f"Failure details written to {manifest}")
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
