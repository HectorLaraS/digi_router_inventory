from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import requests
from dotenv import load_dotenv
from requests.auth import HTTPBasicAuth


BASE_DIR = Path(__file__).resolve().parent.parent

load_dotenv(BASE_DIR / ".env")


def get_required_env(name: str) -> str:
    value = os.getenv(name)

    if not value:
        raise RuntimeError(
            f"Missing required environment variable: {name}"
        )

    return value.strip()


def build_url(base_url: str, endpoint_or_uri: str) -> str:
    base_url = base_url.rstrip("/") + "/"
    endpoint_or_uri = endpoint_or_uri.lstrip("/")

    return urljoin(base_url, endpoint_or_uri)


def fetch_config_inventory() -> list[dict[str, Any]]:

    base_url = get_required_env("DIGI_BASE_URL")
    digi_user = get_required_env("DIGI_USER")
    digi_pass = get_required_env("DIGI_PASS")

    inventory_endpoint = os.getenv(
        "DIGI_CONFIG_INVENTORY_ENDPOINT",
        "/ws/v1/configs/inventory"
    )

    page_size = int(os.getenv("DIGI_PAGE_SIZE", "1000"))

    timeout_seconds = int(
        os.getenv("DIGI_TIMEOUT_SECONDS", "30")
    )

    auth = HTTPBasicAuth(digi_user, digi_pass)

    endpoint = f"{inventory_endpoint}?size={page_size}"

    all_templates: list[dict[str, Any]] = []

    page_number = 1

    while endpoint:

        url = build_url(base_url, endpoint)

        print(f"\nRequesting page {page_number}: {url}")

        response = requests.get(
            url,
            auth=auth,
            timeout=timeout_seconds,
            headers={
                "Accept": "application/json"
            },
        )

        print(f"HTTP Status Code: {response.status_code}")

        if not response.ok:
            print(f"Response body: {response.text}")
            response.raise_for_status()

        payload = response.json()

        print("\nRaw API Response:")
        print(json.dumps(
            payload,
            indent=4,
            ensure_ascii=False
        ))

        templates = payload.get("list")

        if not isinstance(templates, list):
            raise RuntimeError(
                "Unexpected API response: 'list' is not a list."
            )

        all_templates.extend(templates)

        print(
            f"\nPage {page_number} received."
            f"\nTemplates in page: {len(templates)}"
            f"\nTotal so far: {len(all_templates)}"
        )

        next_uri = payload.get("next_uri")

        if next_uri:
            endpoint = next_uri
            page_number += 1
            time.sleep(0.2)
        else:
            endpoint = None

    return all_templates


def main() -> None:

    print("=" * 80)
    print("DIGI CONFIG INVENTORY - API TEST")
    print("=" * 80)

    try:

        templates = fetch_config_inventory()

        print("\n" + "=" * 80)
        print("CONFIG INVENTORY SUMMARY")
        print("=" * 80)

        print(f"Total templates collected: {len(templates)}")

        for index, template in enumerate(templates, start=1):

            print(f"\n--- Template {index} ---")

            print(json.dumps(
                template,
                indent=4,
                ensure_ascii=False
            ))

        print("\n" + "=" * 80)
        print("TEST COMPLETED SUCCESSFULLY")
        print("=" * 80)

    except requests.exceptions.RequestException as error:
        print(f"\nHTTP Request Error: {error}")
        raise SystemExit(1)

    except Exception as error:
        print(f"\nUnexpected Error: {error}")
        raise SystemExit(1)


if __name__ == "__main__":
    main()