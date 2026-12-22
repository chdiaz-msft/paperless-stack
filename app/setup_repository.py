"""Run `python setup_repository.py smoke` to provision, verify and stop the lab.

`setup` leaves it running; `stop` stops just this project. Keep the ignored
repository.env, repository.token and task markers alongside the named volumes.
"""

import argparse
import hashlib
import json
import secrets
import subprocess
import time
from http import HTTPStatus
from pathlib import Path
from typing import Any

import pymupdf
import requests

from documents.extraction import analyze, extract, propose
from documents.paperless import Client

ROOT = Path(__file__).resolve().parent
LOCAL = ROOT / ".local"
ENV = LOCAL / "repository.env"
TOKEN = LOCAL / "repository.token"
URL = "http://127.0.0.1:58081"
PROJECT = "document-lab-repository"
SUPPLIER_A_GROUPS = 8
SUPPLIER_A = "83210732a35022f5f5b3b05e29a94a89109951b83a3271855ee9b0eda5a4577b"


def compose(*args: str) -> str:
    return subprocess.run(
        ["docker", "compose", "-p", PROJECT, "-f", "compose.repository.yaml", "--env-file", str(ENV), *args],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def start() -> Client:
    LOCAL.mkdir(exist_ok=True)
    if not ENV.exists():
        with ENV.open("x", encoding="ascii") as stream:
            for key in ("REPOSITORY_SECRET", "REPOSITORY_PASSWORD"):
                stream.write(f"{key}={secrets.token_hex(36)}\n")
    compose("up", "-d", "--pull", "never")
    if compose("port", "repository", "8000") != "127.0.0.1:58081":
        raise RuntimeError("Unexpected repository port")
    config = dict(line.split("=", 1) for line in ENV.read_text().splitlines())
    with requests.Session() as session:
        session.trust_env = False
        for _ in range(90):
            try:
                reply = session.get(URL + "/", timeout=3, allow_redirects=False)
                if reply.status_code in (HTTPStatus.OK, HTTPStatus.FOUND):
                    break
            except requests.RequestException:
                pass
            time.sleep(2)
        else:
            raise RuntimeError("Repository unavailable")
        if TOKEN.exists():
            return Client(URL, TOKEN.read_text().strip())
        response = session.post(
            URL + "/api/token/",
            timeout=10,
            allow_redirects=False,
            json={"username": "labadmin", "password": config["REPOSITORY_PASSWORD"]},
        )
        response.raise_for_status()
        token: str = response.json()["token"]
        with TOKEN.open("x", encoding="ascii") as stream:
            stream.write(token)
        return Client(URL, token)


def provision(client: Client) -> tuple[dict[str, Any], int]:
    def ensure(path: str, names: tuple[str, ...], key: str = "name", **extra: str | bool) -> dict[str, int]:
        page = client._json("GET", path, params={"page_size": 100})
        if page["next"]:
            raise RuntimeError("Unexpected repository inventory")
        index = {entry[key]: entry["id"] for entry in page["results"]}
        for name in names:
            if name not in index:
                record = client._json("POST", path, json={key: name, **extra})
                index[name] = record["id"]
        return {name: index[name] for name in names}

    mapping: dict[str, Any] = {
        "types": ensure(
            "document_types/",
            (
                "Purchase Order",
                "Invoice",
                "Packing List",
                "Bill of Lading",
                "Pick List",
                "Overstock Sheet",
            ),
        ),
        "vendors": ensure("correspondents/", ("Synthetic Supplier A", "Synthetic Supplier B")),
        "fields": ensure(
            "custom_fields/",
            (
                "DOC_ID",
                "DOC_DATE",
                "TOTAL_AMOUNT",
                "BOL_NUMBER",
                "SHIPMENT_NO",
            ),
            data_type="string",
        ),
    }
    operator = ensure("users/", ("laboperator",), key="username", password=secrets.token_hex(32), is_active=True)[
        "laboperator"
    ]
    mapping["operators"] = {"laboperator": operator}
    (LOCAL / "repository-mapping.json").write_text(json.dumps(mapping, indent=2))
    print("Provisioned six types, two synthetic vendors, five text fields and lab operator.")
    return mapping, operator


def check(condition: object, stage: str) -> None:
    if not condition:
        raise RuntimeError(f"Repository check failed: {stage}")


def ingest(client: Client, pdf: bytes, name: str) -> int:
    # A lost POST response requires manual reconciliation, not another upload.
    marker = LOCAL / f"{name}.task"
    if not marker.exists():
        marker.touch(exist_ok=False)
        marker.write_text(client.upload(pdf, name + ".pdf"))
    task_id = marker.read_text()
    check(task_id, "reconcile prior upload")
    for _ in range(90):
        result = client.task(task_id)
        if result["status"] == "success":
            document_id: int = result["document_id"]
            return document_id
        check(result["status"] == "pending", result["error"])
        time.sleep(2)
    raise RuntimeError("Task pending; rerun smoke to reconcile")


def smoke(client: Client, mapping: dict[str, Any], operator: int) -> None:
    data = (ROOT.parent / "phase1" / "fixtures" / "supplier-a.pdf").read_bytes()
    check(hashlib.sha256(data).hexdigest() == SUPPLIER_A, "synthetic fixture digest")
    pages = analyze(data)
    groups = propose(pages)
    check(len(groups) == SUPPLIER_A_GROUPS, "synthetic group count")
    document_ids: set[int] = set()
    for index, group in enumerate(groups, start=1):
        values = extract(pages, group)
        check(not values["issues"], "synthetic extraction")
        headers = values["headers"]
        with pymupdf.open(stream=data, filetype="pdf") as source, pymupdf.open() as out:
            for number in group:
                out.insert_pdf(source, from_page=number - 1, to_page=number - 1)
            pdf: bytes = out.tobytes(garbage=4, no_new_id=True)
        pk = ingest(client, pdf, f"supplier-a-{index}")
        document_ids.add(pk)
        check(client.original(pk) == pdf, "byte-identical original")
        grants = {"view": {"users": [operator]}, "change": {"users": [operator]}}
        client.update(pk, {"set_permissions": grants})
        check(client.allowed(pk, "laboperator"), "view grant")
        check(client.allowed(pk, "laboperator", change=True), "change grant")
        check(not client.allowed(pk, "labadmin", change=True), "no implicit service access")
        payload = {
            "document_type": mapping["types"][values["doc_type"]],
            "correspondent": mapping["vendors"][headers["VENDOR_NAME"]],
            "custom_fields": [
                {"field": field, "value": headers[key]} for key, field in mapping["fields"].items() if headers.get(key)
            ],
        }
        client.update(pk, payload)
        detail = client.detail(pk)
        for key in ("document_type", "correspondent"):
            check(detail[key] == payload[key], key)
        check(
            {item["field"]: item["value"] for item in detail["custom_fields"]}
            == {item["field"]: item["value"] for item in payload["custom_fields"]},
            "custom fields",
        )
        print(f"Synthetic group {index}: task, original, grants and metadata verified.")
    check(len(document_ids) == len(groups), "unique ingest count")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("setup", "smoke", "stop"))
    action = parser.parse_args().action
    if action == "stop":
        compose("stop")
    else:
        try:
            client = start()
            mapping, operator = provision(client)
            if action == "smoke":
                smoke(client, mapping, operator)
        finally:
            if action == "smoke" and ENV.exists():
                compose("stop")
