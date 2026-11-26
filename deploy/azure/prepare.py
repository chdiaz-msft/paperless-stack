"""Prepare a private migration bundle from the existing local Docker demo."""

import argparse
import json
import secrets
import shutil
import subprocess
import tarfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
DEPLOY = Path(__file__).resolve().parent


def run(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def container_env(name):
    result = run("docker", "inspect", name, capture_output=True, text=True)
    return dict(
        entry.split("=", 1)
        for entry in json.loads(result.stdout)[0]["Config"]["Env"]
    )


def write_env(path, values):
    for key, value in values.items():
        if "\n" in value or "\r" in value:
            raise ValueError(f"Multiline environment variable not supported: {key}")
    path.write_text(
        "".join(f"{key}='{value.replace(chr(39), chr(92) + chr(39))}'\n"
                for key, value in values.items()),
        encoding="utf-8",
    )


def configure_users(host):
    local = DEPLOY / ".local"
    access = local / "access.json"
    credentials = json.loads(access.read_text())
    for key, value in {
        "library_username": "demo",
        "library_password": secrets.token_urlsafe(24),
        "admin_username": "staging-admin",
        "admin_password": secrets.token_urlsafe(30),
        "assistant_token": secrets.token_hex(20),
    }.items():
        credentials.setdefault(key, value)
    access.write_text(json.dumps(credentials, indent=2), encoding="utf-8")
    (local / "demo-access.txt").write_text(
        "Pacoa staging demo\n\n"
        f"Document library: {credentials['library']}\n"
        f"Username: {credentials['library_username']}\n"
        f"Password: {credentials['library_password']}\n\n"
        f"Reading assistant: {credentials['assistant']}\n"
        f"Browser password-prompt username: {credentials['gateway_username']}\n"
        f"Browser password-prompt password: {credentials['gateway_password']}\n",
        encoding="utf-8",
    )
    options = [
        "-i", str(local / "id_ed25519"),
        "-o", "StrictHostKeyChecking=yes",
        "-o", "UserKnownHostsFile=" + str(local / "known_hosts"),
    ]
    target = f"azureuser@{host}"
    source = (
        "import os\nos.environ['STAGING_CREDENTIALS']="
        + repr(json.dumps(credentials)) + "\n"
        + (DEPLOY / "configure-users.py").read_text()
    )
    run("ssh", *options, target,
        "cd /opt/paperless && docker compose exec -T paperless python manage.py shell",
        input=source, text=True)
    run("ssh", *options, target,
        "cd /opt/paperless && docker compose exec -T paperless document_index reindex")
    env_file = local / "runtime" / "secrets" / "gpt.env"
    lines = env_file.read_text().splitlines()
    env_file.write_text("\n".join(
        "PAPERLESS_API_TOKEN='" + credentials["assistant_token"] + "'"
        if line.startswith("PAPERLESS_API_TOKEN=") else line
        for line in lines
    ) + "\n", encoding="utf-8")
    run("scp", *options, str(env_file), target + ":/opt/paperless/secrets/gpt.env")
    run("ssh", *options, target,
        "cd /opt/paperless && chmod 600 secrets/gpt.env "
        "&& docker compose up -d paperless-gpt && rm -f migration.tar.gz")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True)
    parser.add_argument(
        "--configure-users", action="store_true",
        help="Initialize staging accounts over SSH; invalidates imported logins and tokens.",
    )
    args = parser.parse_args()
    if args.configure_users:
        configure_users(args.host)
        return
    runtime = DEPLOY / ".local" / "runtime"
    if runtime.exists():
        raise SystemExit("Runtime already exists; preserve it rather than overwriting.")
    runtime.mkdir(parents=True)
    (runtime / "secrets").mkdir()
    paperless = {
        key: value for key, value in container_env("paperless-ngx").items()
        if key.startswith("PAPERLESS_") or key == "TZ"
    }
    db_password = secrets.token_urlsafe(36)
    paperless.update(PAPERLESS_DBPASS=db_password, PAPERLESS_DBHOST="postgres")
    write_env(runtime / "secrets" / "paperless.env", paperless)
    write_env(runtime / "secrets" / "postgres.env", {
        "POSTGRES_DB": paperless["PAPERLESS_DBNAME"],
        "POSTGRES_USER": paperless["PAPERLESS_DBUSER"],
        "POSTGRES_PASSWORD": db_password,
    })
    gpt_keys = [
        line.split("=", 1)[0].strip()
        for line in (ROOT / "paperless-gpt" / ".env").read_text().splitlines()
        if line.strip() and not line.lstrip().startswith("#") and "=" in line
    ]
    current_gpt = container_env("paperless-gpt")
    write_env(runtime / "secrets" / "gpt.env", {
        key: current_gpt[key] for key in gpt_keys
    })
    gateway_password = secrets.token_urlsafe(24)
    hashed = run(
        "docker", "run", "--rm",
        "caddy@sha256:4c6e91c6ed0e2fa03efd5b44747b625fec79bc9cd06ac5235a779726618e530d",
        "caddy", "hash-password", "--plaintext", gateway_password,
        capture_output=True, text=True,
    ).stdout.strip()
    write_env(runtime / ".env", {
        "STAGING_HOST": args.host, "GATEWAY_USER": "pacoa", "GATEWAY_HASH": hashed,
    })
    (DEPLOY / ".local" / "access.json").write_text(json.dumps({
        "library": f"https://{args.host}",
        "assistant": f"https://{args.host}:8443",
        "gateway_username": "pacoa",
        "gateway_password": gateway_password,
    }, indent=2), encoding="utf-8")
    for name in ["compose.yaml", "Caddyfile", "backup.sh", "restore.sh"]:
        (runtime / name).write_bytes((DEPLOY / name).read_bytes().replace(b"\r\n", b"\n"))
    # Freeze application writers, not PostgreSQL's live data directory.
    try:
        run("docker", "stop", "paperless-gpt", "paperless-ngx")
        run("docker", "exec", "postgres", "sh", "-c",
            'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc -f /tmp/pacoa-staging.dump')
        run("docker", "cp", "postgres:/tmp/pacoa-staging.dump",
            str(runtime / "database.dump"))
        for source, target in [
            ("paperless/data", "paperless/data"),
            ("paperless/media", "paperless/media"),
            ("paperless-gpt/config", "gpt/config"),
            ("paperless-gpt/prompts", "gpt/prompts"),
            ("paperless-gpt/db", "gpt/db"),
        ]:
            shutil.copytree(ROOT / source, runtime / "state" / target)
    finally:
        run("docker", "start", "paperless-ngx", "paperless-gpt")
        run("docker", "exec", "postgres", "rm", "-f", "/tmp/pacoa-staging.dump")
    with tarfile.open(DEPLOY / ".local" / "migration.tar.gz", "w:gz") as archive:
        for entry in runtime.iterdir():
            archive.add(entry, arcname=entry.name)
    print("Private migration bundle prepared under deploy/azure/.local (gitignored).")


if __name__ == "__main__":
    main()
