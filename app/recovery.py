"""Back up local DB originals. Use manage.py recover_archive for standalone Blob copies."""

import argparse
import hashlib
import json
import re
import subprocess
import uuid
from pathlib import Path
from typing import IO, Any

ROOT = Path(__file__).resolve().parent
BACKUPS = ROOT / ".local" / "backups"
COMPOSE = [
    "docker",
    "compose",
    "-p",
    "document-lab",
    "-f",
    "compose.yaml",
    "--env-file",
    str(ROOT / ".local" / "lab.env"),
    "exec",
    "-T",
    "db",
]
REPOSITORY = "document-lab-repository"
VOLUMES = ("data", "media", "consume", "export", "queue")
TABLES = (
    "documents_source",
    "documents_source_viewers",
    "documents_batch",
    "documents_upload",
    "documents_document",
    "documents_projection",
    "documents_line",
    "documents_poreference",
    "documents_run",
    "documents_event",
    "documents_vendoralias",
    "auth_user",
    "auth_group",
    "auth_user_groups",
    "auth_permission",
    "auth_group_permissions",
    "auth_user_user_permissions",
)


def require_stopped() -> None:
    running = subprocess.check_output(
        ["docker", "ps", "-q", "--filter", f"label=com.docker.compose.project={REPOSITORY}"]
    )
    if running.strip():
        raise SystemExit("Stop the isolated repository first.")


def volume_archive(project: str, *, restore: bool, stream: IO[bytes]) -> None:
    if restore:
        if not re.fullmatch(r"restore_[0-9a-f]{32}", project):
            raise SystemExit("Refusing non-isolated restore target.")
        existing = subprocess.check_output(["docker", "volume", "ls", "-q"], text=True)
        if any(name.startswith(project + "_") for name in existing.splitlines()):
            raise SystemExit("Restore volume already exists.")
    elif project != REPOSITORY:
        raise SystemExit("Unexpected repository project.")
    command = ["docker", "run", "--rm", "--network", "none", "--pull", "never", "-i"]
    for name in VOLUMES:
        volume = f"{project}_{name}"
        if restore:
            subprocess.run(["docker", "volume", "create", volume], check=True, stdout=subprocess.DEVNULL)
        else:
            subprocess.run(["docker", "volume", "inspect", volume], check=True, stdout=subprocess.DEVNULL)
        command.extend(["-v", f"{volume}:/snapshot/{name}" + ("" if restore else ":ro")])
    command.extend(["redis:8", "tar", "-C", "/snapshot"])
    if restore:
        subprocess.run([*command, "-xf", "-"], stdin=stream, check=True)
        stream.seek(0)
        subprocess.run([*command, "-df", "-"], stdin=stream, check=True, stdout=subprocess.DEVNULL)
    else:
        subprocess.run([*command, "-cf", "-", *VOLUMES], stdout=stream, check=True)


def digest_of(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def db(
    *args: str, stdin: IO[bytes] | None = None, stdout: IO[bytes] | int | None = None
) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run([*COMPOSE, *args], cwd=ROOT, check=True, stdin=stdin, stdout=stdout)


def inventory(database: str, *, legacy: bool = False) -> dict[str, Any]:
    # Hash ordered rows, not just counts: corrections, grants and links can
    # change in place. Original bytes are verified separately below.
    fingerprints = []
    for table in TABLES:
        row = "to_jsonb(t)" if table != "documents_source" else "to_jsonb(t) - 'data'"
        fingerprints.append(f"""
            '{table}', (SELECT encode(sha256(convert_to(coalesce(string_agg(
                encode(sha256(convert_to(({row})::text, 'UTF8')), 'hex'), '' ORDER BY id
            ), ''), 'UTF8')), 'hex') FROM {table} t)
        """)  # noqa: S608 -- identifiers come from the constant TABLES tuple
    extra = "" if legacy else ", 'fingerprints', json_build_object(" + ",".join(fingerprints) + ")"
    query = f"""
    SELECT json_build_object(
        'integrity', (SELECT bool_and(encode(sha256(data),'hex') = sha256) FROM documents_source),
        'sources', (SELECT count(*) FROM documents_source),
        'documents', (SELECT count(*) FROM documents_document),
        'rows', (SELECT count(*) FROM documents_line),
        'links', (SELECT count(*) FROM documents_poreference),
        'events', (SELECT count(*) FROM documents_event),
        'permissions', (SELECT count(*) FROM auth_user_user_permissions),
        'reviewed', (SELECT count(*) FROM documents_document WHERE state = 'Indexed'),
        'schema', (SELECT max(name) FROM django_migrations WHERE app='documents')
        {extra}
    )
    """  # noqa: S608 -- only constant identifiers are interpolated
    result = db("psql", "-U", "documents", "-d", database, "-Atc", query, stdout=subprocess.PIPE)
    counts: dict[str, Any] = json.loads(result.stdout)
    return counts


def configuration(repository: bool) -> dict[str, Any]:
    files = ("compose.yaml", "compose.repository.yaml", "requirements.txt", "requirements-ocr.txt")
    result: dict[str, Any] = {"format": 2, "configuration": {name: (ROOT / name).read_text() for name in files}}
    if repository:
        result["mapping"] = json.loads((ROOT / ".local" / "repository-mapping.json").read_text())
    return result


def main() -> None:  # noqa: C901, PLR0912, PLR0915 -- pre-existing; see GUARDRAILS_TODO.md
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("backup", "restore-copy"))
    parser.add_argument("id", type=uuid.UUID, nargs="?")
    parser.add_argument("--repository", action="store_true", help="Include stopped lab repository volumes")
    args = parser.parse_args()
    if (args.operation == "backup") != (args.id is None):
        parser.error("Use backup without an ID or restore-copy with a backup UUID.")
    key = args.id or uuid.uuid4()
    BACKUPS.mkdir(parents=True, exist_ok=True)
    archive = BACKUPS / f"{key}.dump"
    metadata = archive.with_suffix(".json")
    repo = archive.with_suffix(".tar")
    if args.operation == "backup":
        if args.repository:
            require_stopped()
        manifest = configuration(args.repository)
        before = inventory("documents")
        if before["integrity"] is False:
            raise SystemExit("Local integrity check failed. For standalone copies use manage.py recover_archive.")
        if args.repository:
            with repo.open("xb") as stream:
                volume_archive(REPOSITORY, restore=False, stream=stream)
        with archive.open("xb") as stream:
            db("pg_dump", "-U", "documents", "-Fc", "documents", stdout=stream)
        if args.repository:
            require_stopped()
        if inventory("documents") != before or configuration(args.repository) != manifest:
            raise SystemExit("Lab changed during backup. Quiesce the lab and repeat.")
        if args.repository:
            manifest["repository"] = digest_of(repo)
        manifest.update(sha256=digest_of(archive), inventory=before)
        with metadata.open("x") as output:
            json.dump(manifest, output, indent=2)
        print(key)
    else:
        target = "restore_" + uuid.uuid4().hex
        expected = json.loads(metadata.read_text())
        if expected.get("format", 1) not in (1, 2):
            raise SystemExit("Unsupported backup format.")
        if args.repository and "repository" not in expected:
            raise SystemExit("No repository in this backup.")
        if digest_of(archive) != expected["sha256"]:
            raise SystemExit("Archive hash mismatch.")
        if "repository" in expected:
            if digest_of(repo) != expected["repository"]:
                raise SystemExit("Repository archive hash mismatch.")
            with repo.open("rb") as stream:
                volume_archive(target, restore=True, stream=stream)
        with archive.open("rb") as stream:
            db("createdb", "-U", "documents", target)
            db("pg_restore", "-U", "documents", "-d", target, "--single-transaction", stdin=stream)
        if inventory(target, legacy=expected.get("format", 1) == 1) != expected["inventory"]:
            raise SystemExit(f"Restore mismatch in {target}.")
        print(target, {k: v for k, v in expected["inventory"].items() if k != "fingerprints"})


if __name__ == "__main__":
    main()
