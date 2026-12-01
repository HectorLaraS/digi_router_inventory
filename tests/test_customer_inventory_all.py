from __future__ import annotations

import os
import time
from collections import Counter
from pathlib import Path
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


def fetch_inventory() -> list[dict]:

    base_url = get_required_env("DIGI_BASE_URL")
    digi_user = get_required_env("DIGI_USER")
    digi_pass = get_required_env("DIGI_PASS")

    inventory_endpoint = os.getenv(
        "DIGI_INVENTORY_ENDPOINT",
        "/ws/v1/devices/inventory"
    )

    page_size = int(os.getenv("DIGI_PAGE_SIZE", "1000"))

    timeout_seconds = int(
        os.getenv("DIGI_TIMEOUT_SECONDS", "30")
    )

    auth = HTTPBasicAuth(digi_user, digi_pass)

    headers = {
        "Accept": "application/json",
        "account-filter": "all"
    }

    endpoint = f"{inventory_endpoint}?size={page_size}"

    all_devices = []
    page_number = 1

    while endpoint:

        url = urljoin(
            base_url.rstrip("/") + "/",
            endpoint.lstrip("/")
        )

        print(f"\nRequesting page {page_number}: {url}")

        response = requests.get(
            url,
            auth=auth,
            headers=headers,
            timeout=timeout_seconds
        )

        print(f"HTTP Status Code: {response.status_code}")

        if not response.ok:
            print(response.text)
            response.raise_for_status()

        payload = response.json()

        devices = payload.get("list")

        if not isinstance(devices, list):
            raise RuntimeError(
                "Unexpected API response: 'list' is not a list."
            )

        all_devices.extend(devices)

        print(f"Devices in page : {len(devices)}")
        print(f"Total collected : {len(all_devices)}")

        endpoint = payload.get("next_uri")

        if endpoint:
            page_number += 1
            time.sleep(0.2)

    return all_devices


def main() -> None:

    print("=" * 80)
    print("DIGI CUSTOMER INVENTORY - ALL ACCOUNTS")
    print("=" * 80)

    devices = fetch_inventory()

    if not devices:
        print("No devices found.")
        return

    customer_counter = Counter(
        device.get("customer_id", None)
        for device in devices
    )

    total_devices = len(devices)

    total_customers = len([
        customer_id
        for customer_id in customer_counter
        if customer_id is not None
    ])

    print("\n" + "=" * 80)
    print("CUSTOMER INVENTORY SUMMARY")
    print("=" * 80)

    print(f"Total devices       : {total_devices:,}")
    print(f"Unique customer IDs : {total_customers}")
    print(f"Missing customer ID : {customer_counter.get(None, 0)}")

    print("\n" + "-" * 60)

    print(
        f"{'Customer ID':<20}"
        f"{'Device Count':>15}"
        f"{'Percentage':>15}"
    )

    print("-" * 60)

    for customer_id, count in customer_counter.most_common():

        percentage = count / total_devices * 100

        customer_label = (
            str(customer_id)
            if customer_id is not None
            else "Missing"
        )

        print(
            f"{customer_label:<20}"
            f"{count:>15,}"
            f"{percentage:>14.2f}%"
        )

    print("-" * 60)

    print(
        f"{'TOTAL':<20}"
        f"{total_devices:>15,}"
        f"{100:>14.2f}%"
    )

    print("\nTEST COMPLETED SUCCESSFULLY")


if __name__ == "__main__":
    main()