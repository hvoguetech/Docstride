#!/usr/bin/env python3
"""Provision an OpenFGA store + authorization model from app/rbac/model.fga.

Run once per environment against a running OpenFGA server. It:
  1. creates a store (or reuses one via --store-id),
  2. transforms model.fga (DSL) → JSON authorization model, and
  3. writes the model, printing the STORE_ID + AUTHORIZATION_MODEL_ID to set in env.

The DSL→JSON transform uses the `fga` CLI (https://github.com/openfga/cli):
    brew install openfga/tap/fga      # or: go install github.com/openfga/cli/cmd/fga@latest
The Python SDK does not parse DSL, so the CLI (or a prebuilt JSON model) is required.

Usage:
    export FGA_API_URL=http://localhost:8080        # your OpenFGA server
    # export FGA_API_TOKEN=...                       # if the server needs auth
    python3 scripts/fga_bootstrap.py                 # create a new store
    python3 scripts/fga_bootstrap.py --store-id <id> # add a model version to an existing store

Then put the printed values in your .env:
    RBAC_FGA_ENABLED=true
    FGA_STORE_ID=<store id>
    FGA_AUTHORIZATION_MODEL_ID=<model id>
"""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

# Make `app` importable when run from apps/api or the repo root.
_API_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_API_DIR))

MODEL_FGA = _API_DIR / "app" / "rbac" / "model.fga"


def _transform_dsl_to_json(path: Path) -> dict:
    """model.fga (DSL) → authorization-model dict via the `fga` CLI."""
    try:
        out = subprocess.run(
            ["fga", "model", "transform", "--file", str(path)],
            capture_output=True, text=True, check=True,
        )
    except FileNotFoundError:
        sys.exit(
            "error: the `fga` CLI is not installed (needed to transform the DSL model).\n"
            "  brew install openfga/tap/fga\n"
            "  # or: go install github.com/openfga/cli/cmd/fga@latest"
        )
    except subprocess.CalledProcessError as exc:
        sys.exit(f"error: `fga model transform` failed:\n{exc.stderr}")
    return json.loads(out.stdout)


def main() -> None:
    ap = argparse.ArgumentParser(description="Provision an OpenFGA store + model")
    ap.add_argument("--store-id", help="reuse an existing store instead of creating one")
    ap.add_argument("--store-name", default="atlas-docs", help="name for a newly created store")
    args = ap.parse_args()

    api_url = os.environ.get("FGA_API_URL", "http://localhost:8080")
    api_token = os.environ.get("FGA_API_TOKEN")

    if not MODEL_FGA.exists():
        sys.exit(f"error: model file not found at {MODEL_FGA}")
    model_json = _transform_dsl_to_json(MODEL_FGA)

    from openfga_sdk import ClientConfiguration
    from openfga_sdk.sync import OpenFgaClient

    cfg_kwargs = dict(api_url=api_url)
    if api_token:
        from openfga_sdk.credentials import CredentialConfiguration, Credentials

        cfg_kwargs["credentials"] = Credentials(
            method="api_token",
            configuration=CredentialConfiguration(api_token=api_token),
        )

    store_id = args.store_id
    if not store_id:
        with OpenFgaClient(ClientConfiguration(**cfg_kwargs)) as client:
            from openfga_sdk.models.create_store_request import CreateStoreRequest

            created = client.create_store(CreateStoreRequest(name=args.store_name))
            store_id = created.id
            print(f"created store {args.store_name!r}: {store_id}")

    with OpenFgaClient(ClientConfiguration(store_id=store_id, **cfg_kwargs)) as client:
        resp = client.write_authorization_model(model_json)
        model_id = getattr(resp, "authorization_model_id", None) or getattr(resp, "id", None)

    print("\n# --- add these to your .env ---")
    print("RBAC_FGA_ENABLED=true")
    print(f"FGA_STORE_ID={store_id}")
    print(f"FGA_AUTHORIZATION_MODEL_ID={model_id}")


if __name__ == "__main__":
    main()
