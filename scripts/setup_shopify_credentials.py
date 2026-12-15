"""Human-operated local credential enrollment. Never run with secrets in agent tasks."""

import argparse
import getpass
import json
import os
import sys
from pathlib import Path
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "api" / "src"))

from app.ingestion.service.credentials import credential_paths
from app.settings import Settings
from cryptography.fernet import Fernet
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url


def main():
    parser = argparse.ArgumentParser(description="Save encrypted backend-only Shopify credentials.")
    parser.add_argument("connector_id", type=UUID)
    args = parser.parse_args()
    settings = Settings()
    url = make_url(settings.database_url.get_secret_value()) if settings.database_url else None
    if (
        settings.env != "local"
        or settings.secrets_backend != "devfile"
        or not url
        or url.host not in {"localhost", "127.0.0.1"}
        or url.database != "rci_local"
    ):
        raise SystemExit("This helper only accepts local/devfile and localhost rci_local.")
    engine = create_engine(url, hide_parameters=True)
    try:
        with engine.connect() as conn:
            row = (
                conn.execute(
                    text("SELECT * FROM ing.connector WHERE id=:id"), {"id": args.connector_id}
                )
                .mappings()
                .one_or_none()
            )
            if row is None:
                raise SystemExit("Connection not found. Add the store in Channels first.")
            data = {
                "workspace_id": str(row["workspace_id"]),
                "shop_domain": row["config"]["shop_domain"],
                "auth_mode": row["config"]["auth_mode"],
            }
        print(f"Configure {data['shop_domain']} ({data['auth_mode']}).")
        root, key, target = credential_paths(args.connector_id)
        if target.exists() and input("Replace existing credentials? Type REPLACE: ") != "REPLACE":
            raise SystemExit("Existing credentials preserved.")
        if data["auth_mode"] == "client_credentials" and (
            input("App and store belong to the same Shopify organization? Type YES: ") != "YES"
        ):
            # Client credentials only work inside one Dev Dashboard organization; an app that is
            # installed from elsewhere authenticates with its offline Admin API token instead.
            if input("Switch this connection to an offline Admin API token? Type SWITCH: ") != (
                "SWITCH"
            ):
                raise SystemExit("Use an offline token for a store in a different organization.")
            _switch_auth_mode(engine, args.connector_id, row["workspace_id"], "offline_token")
            data["auth_mode"] = "offline_token"
            print("Connection switched to offline token; verify it again after saving.")
        elif data["auth_mode"] == "offline_token" and (
            input("Use the app's client ID and secret instead of a token? Type CLIENT: ")
            == "CLIENT"
        ):
            _switch_auth_mode(engine, args.connector_id, row["workspace_id"], "client_credentials")
            data["auth_mode"] = "client_credentials"
            print("Connection switched to client ID and secret; verify it again after saving.")
        if data["auth_mode"] == "client_credentials":
            data["client_id"] = getpass.getpass("Shopify app client ID (hidden): ").strip()
            data["client_secret"] = getpass.getpass("Shopify app client secret (hidden): ").strip()
            if not data["client_id"] or not data["client_secret"]:
                raise SystemExit("Client ID and secret are required.")
        else:
            data["access_token"] = getpass.getpass(
                "Installed app's offline Admin API access token (hidden): "
            ).strip()
            if not data["access_token"]:
                raise SystemExit("An access token is required.")
        root.mkdir(parents=True, exist_ok=True)
        if not key.exists():
            with key.open("xb") as output:
                output.write(Fernet.generate_key())
            os.chmod(key, 0o600)
        encoded = Fernet(key.read_bytes()).encrypt(json.dumps(data).encode())
        temporary = root / f"{args.connector_id}.pending"
        with temporary.open("xb") as output:
            output.write(encoded)
        os.chmod(temporary, 0o600)
        temporary.replace(target)
        print("Encrypted credentials saved. Return to Channels and choose Verify connection.")
    finally:
        engine.dispose()


def _switch_auth_mode(engine, connector_id, workspace_id, mode: str) -> None:
    """Change the connection's authentication method (needs verification again), audited."""
    with engine.begin() as conn:
        conn.execute(
            text("""UPDATE ing.connector
                    SET config = jsonb_set(config, '{auth_mode}', to_jsonb(CAST(:mode AS text))),
                      status = 'pending_auth', last_error = NULL, revision = revision + 1,
                      updated_at = now()
                    WHERE id = :id AND status IN ('pending_auth', 'disconnected', 'revoked')"""),
            {"id": connector_id, "mode": mode},
        )
        conn.execute(
            text("""INSERT INTO platform.audit_log(workspace_id, actor_kind, action, entity_type,
                      entity_id, after, trace_id)
                    VALUES (:ws, 'system', 'connector.auth_mode_switched', 'connector', :id,
                            CAST(:after AS jsonb), 'local-cli')"""),
            {
                "ws": workspace_id,
                "id": str(connector_id),
                "after": json.dumps({"auth_mode": mode, "via": "local setup script"}),
            },
        )


if __name__ == "__main__":
    main()
