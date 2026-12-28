#!/usr/bin/env python3
"""Render hearth/registry.yaml into hearth/generated/ and docs/hearth_models.md.

It also renders the build sandbox's OpenCode config into hearth/generated/opencode/ (the model's context limit
follows the profile).

scripts/hearth_render.py                    # render the active profile (HEARTH_PROFILE, default one-card)
scripts/hearth_render.py --profile home     # a named profile
scripts/hearth_render.py --check            # validate only, write nothing
scripts/hearth_render.py --docs             # also rewrite docs/hearth_models.md
scripts/hearth_render.py --list             # models of the profile with availability
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "hearth" / "gateway"))

from hearth_gateway.registry import (  # path set above
    RegistryError,
    active_profile,
    apply_audio_engine,
    availability,
    load_registry,
)
from hearth_gateway.render import (  # path set above
    models_table,
    render_all,
    write_files,
)

DOCS_FILE = ROOT / "docs" / "hearth_models.md"
BUILD_CONFIG = ROOT / "hearth" / "build" / "opencode.system.jsonc.tmpl"
BUILD_AGENT = "hearth-build"


def build_config(template: str, max_len: int) -> str:
    """The sandbox's system OpenCode config: comments stripped, context filled in, the rules repeated on the agent."""
    text = re.sub(r"^\s*//.*$", "", template, flags=re.MULTILINE)
    config = json.loads(text.replace("__GLIMMER_MAX_LEN__", str(int(max_len))))
    config["agents"][BUILD_AGENT]["permissions"] = config["permissions"]
    return json.dumps(config, indent=2) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--registry", type=Path, default=ROOT / "hearth" / "registry.yaml"
    )
    parser.add_argument("--out", type=Path, default=ROOT / "hearth" / "generated")
    parser.add_argument(
        "--profile", help="profile name (default: $HEARTH_PROFILE or one-card)"
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="validate the registry and every profile, write nothing",
    )
    parser.add_argument(
        "--docs", action="store_true", help="rewrite docs/hearth_models.md"
    )
    parser.add_argument(
        "--list", action="store_true", help="print the models of the profile and exit"
    )
    args = parser.parse_args(argv)

    sys.path.insert(0, str(ROOT / "hearth" / "gateway"))

    try:
        written = load_registry(args.registry)
        data = apply_audio_engine(written)
        profile = args.profile or active_profile(data)
        if profile not in data["profiles"]:
            raise RegistryError(f"unknown profile {profile!r}")
    except RegistryError as err:
        print(f"registry error: {err}", file=sys.stderr)
        return 1

    if args.check:
        both = [written, apply_audio_engine(written, {"HEARTH_AUDIO_ENGINE": "shared"})]
        for name in data["profiles"]:
            for variant in both:
                render_all(variant, name)
        print(
            f"registry ok: {len(data['models'])} models, profiles {', '.join(data['profiles'])}"
        )
        return 0
    if args.list:
        names = {m: spec for m, spec in data["models"].items()}
        for item in availability(data, profile, dict(os.environ)):
            spec = names[item.id]
            state = "available" if item.available else f"unavailable ({item.reason})"
            print(f"{item.id:24} {spec['kind']:9} {spec['route']:8} {state}")
        return 0

    for path in write_files(render_all(data, profile), args.out):
        print(f"wrote {path.relative_to(ROOT) if path.is_relative_to(ROOT) else path}")
    max_len = data["profiles"][profile]["glimmer"]["max_len"]
    text = build_config(BUILD_CONFIG.read_text(encoding="utf-8"), max_len)
    for path in write_files({"opencode.jsonc": text}, args.out / "opencode"):
        print(f"wrote {path.relative_to(ROOT) if path.is_relative_to(ROOT) else path}")
    if args.docs:
        DOCS_FILE.write_text(models_table(written), encoding="utf-8")
        print(f"wrote {DOCS_FILE.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
