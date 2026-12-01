from __future__ import annotations

import json
import os
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import pandas as pd
import requests
from dotenv import load_dotenv
from requests.auth import HTTPBasicAuth


BASE_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = BASE_DIR / "output"
LOG_DIR = BASE_DIR / "logs"

OUTPUT_DIR.mkdir(exist_ok=True)
LOG_DIR.mkdir(exist_ok=True)

LOG_FILE = LOG_DIR / "inventory_report.log"


def log(message: str) -> None:
    line = f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} | {message}"
    print(line)
    with open(LOG_FILE, "a", encoding="utf-8") as file:
        file.write(line + "\n")


def get_required_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value.strip()


def build_url(base_url: str, endpoint_or_uri: str) -> str:
    base_url = base_url.rstrip("/") + "/"
    endpoint_or_uri = endpoint_or_uri.lstrip("/")
    return urljoin(base_url, endpoint_or_uri)


def flatten_json(data: dict[str, Any], parent_key: str = "", separator: str = ".") -> dict[str, Any]:
    flattened = {}

    for key, value in data.items():
        new_key = f"{parent_key}{separator}{key}" if parent_key else key

        if isinstance(value, dict):
            flattened.update(flatten_json(value, new_key, separator))
        elif isinstance(value, list):
            flattened[new_key] = ",".join(str(item) for item in value)
        else:
            flattened[new_key] = value

    return flattened


def fetch_inventory() -> list[dict[str, Any]]:
    load_dotenv()

    base_url = get_required_env("DIGI_BASE_URL")
    digi_user = get_required_env("DIGI_USER")
    digi_pass = get_required_env("DIGI_PASS")
    inventory_endpoint = os.getenv("DIGI_INVENTORY_ENDPOINT", "/ws/v1/devices/inventory")
    page_size = int(os.getenv("DIGI_PAGE_SIZE", "1000"))
    timeout_seconds = int(os.getenv("DIGI_TIMEOUT_SECONDS", "30"))

    auth = HTTPBasicAuth(digi_user, digi_pass)

    endpoint = f"{inventory_endpoint}?size={page_size}"
    all_devices: list[dict[str, Any]] = []

    page_number = 1

    while endpoint:
        url = build_url(base_url, endpoint)

        log(f"Requesting page {page_number}: {url}")

        response = requests.get(
            url,
            auth=auth,
            timeout=timeout_seconds,
            headers={
                "Accept": "application/json",
            },
        )
        response.raise_for_status()

        payload = response.json()

        devices = payload.get("list", [])
        if not isinstance(devices, list):
            raise RuntimeError("Unexpected API response: 'list' is not a list.")

        all_devices.extend(devices)

        log(f"Page {page_number} received. Devices in page: {len(devices)}. Total so far: {len(all_devices)}")

        next_uri = payload.get("next_uri")

        if next_uri:
            endpoint = next_uri
            page_number += 1
            time.sleep(0.2)
        else:
            endpoint = None

    return all_devices


def generate_excel_report(devices: list[dict[str, Any]]) -> Path:
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_file = OUTPUT_DIR / f"digi_inventory_report_{timestamp}.xlsx"

    flattened_devices = [flatten_json(device) for device in devices]

    df = pd.DataFrame(flattened_devices)

    preferred_columns = [
        "id",
        "name",
        "type",
        "ip",
        "public_ip",
        "mac",
        "serial_number",
        "connection_status",
        "health_status",
        "location",
        "description",
        "sku",
        "firmware_version",
        "firmware_status",
        "carrier",
        "provider",
        "network",
        "signal_strength",
        "signal_percent",
        "signal_bars",
        "iccid",
        "cellular_modem_id",
        "cellular_modem_version",
        "last_connect",
        "last_disconnect",
        "last_disconnect_reason",
        "last_update",
        "registration_date",
        "group",
        "maintenance_mode",
        "in_maintenance_window",
        "alerts",
        "management_uri",
        "channels_uri",
        "metrics_uri",
    ]

    existing_preferred = [column for column in preferred_columns if column in df.columns]
    remaining_columns = [column for column in df.columns if column not in existing_preferred]
    df = df[existing_preferred + sorted(remaining_columns)]

    with pd.ExcelWriter(output_file, engine="openpyxl") as writer:
        df.to_excel(writer, sheet_name="Digi Inventory", index=False)

        worksheet = writer.sheets["Digi Inventory"]
        worksheet.freeze_panes = "A2"
        worksheet.auto_filter.ref = worksheet.dimensions

        for column_cells in worksheet.columns:
            max_length = 0
            column_letter = column_cells[0].column_letter

            for cell in column_cells:
                value = cell.value
                if value is not None:
                    max_length = max(max_length, len(str(value)))

            worksheet.column_dimensions[column_letter].width = min(max_length + 2, 60)

    return output_file


def main() -> None:
    log("Starting Digi inventory report generation...")

    devices = fetch_inventory()

    if not devices:
        log("No devices found. Excel report was not generated.")
        return

    log(f"Total devices collected: {len(devices)}")

    output_file = generate_excel_report(devices)

    log(f"Excel report generated successfully: {output_file}")


if __name__ == "__main__":
    main()