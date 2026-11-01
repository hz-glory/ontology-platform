#!/usr/bin/env python3
"""Validate ODP ontology packs and overlays.

Usage:
    python validate.py
    python validate.py examples/retail-supply-chain.pack.yaml examples/acme-retail.overlay.yaml
    python validate.py examples/discrete-manufacturing.pack.yaml --no-overlay

Requires: odp-core (which includes pyyaml and jsonschema).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from odp_core.ontology import (
    ValidationResult,
    ValidationStage,
    load_document,
    load_json_schema,
    validate_overlay_semantics,
    validate_pack_semantics,
    validate_schema,
)

ROOT = Path(__file__).resolve().parent
PACK_SCHEMA = ROOT / "odp-ontology-pack.schema.json"
OVERLAY_SCHEMA = ROOT / "odp-ontology-overlay.schema.json"
DEFAULT_PACK = ROOT / "examples" / "retail-supply-chain.pack.yaml"
DEFAULT_OVERLAY = ROOT / "examples" / "acme-retail.overlay.yaml"

STAGE_PREFIX = {
    ValidationStage.PACK_SCHEMA: "pack schema",
    ValidationStage.PACK_SEMANTIC: "pack",
    ValidationStage.OVERLAY_SCHEMA: "overlay schema",
    ValidationStage.OVERLAY_SEMANTIC: "overlay",
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pack", nargs="?", type=Path, default=DEFAULT_PACK)
    parser.add_argument("overlay", nargs="?", type=Path, default=DEFAULT_OVERLAY)
    parser.add_argument(
        "--no-overlay",
        action="store_true",
        help="validate the pack alone instead of pairing it with the default overlay",
    )
    args = parser.parse_args()

    pack_schema = load_json_schema(PACK_SCHEMA)
    overlay_schema = load_json_schema(OVERLAY_SCHEMA)
    pack = load_document(args.pack)
    overlay = None if args.no_overlay else load_document(args.overlay)

    result = ValidationResult()
    result = result.merge(validate_schema(pack_schema, pack, stage=ValidationStage.PACK_SCHEMA))
    if overlay is not None:
        result = result.merge(
            validate_schema(overlay_schema, overlay, stage=ValidationStage.OVERLAY_SCHEMA)
        )
    result = result.merge(validate_pack_semantics(pack))
    if overlay is not None:
        result = result.merge(validate_overlay_semantics(pack, overlay))

    if not result.ok:
        print(f"FAILED: {len(result.errors)} issue(s)")
        for issue in result.errors:
            print(f" - {STAGE_PREFIX[issue.stage]}: {issue.message}")
        return 1

    spec = pack["spec"]
    print("OK")
    print(
        "  objects={} links={} actions={} queries={} shared={} interfaces={}".format(
            len(spec.get("objectTypes", [])),
            len(spec.get("linkTypes", [])),
            len(spec.get("actionTypes", [])),
            len(spec.get("queryTypes", [])),
            len(spec.get("sharedPropertyTypes", [])),
            len(spec.get("interfaces", [])),
        )
    )
    print(f"  pack={args.pack.name} overlay={args.overlay.name if overlay else 'none'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
