from __future__ import annotations

import json
import os
import time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

import pandas as pd
import requests
from dotenv import load_dotenv
from requests.auth import HTTPBasicAuth

BASE_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = BASE_DIR / "output"
LOG_DIR = BASE_DIR / "logs"
OUTPUT_DIR.mkdir(exist_ok=True)
LOG_DIR.mkdir(exist_ok=True)
LOG_FILE = LOG_DIR / "inventory_report_all.log"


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
    return urljoin(base_url.rstrip('/') + '/', endpoint_or_uri.lstrip('/'))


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


def fetch_paginated(env_name: str, default_endpoint: str) -> list[dict[str, Any]]:
    load_dotenv(BASE_DIR / ".env")
    base_url = get_required_env("DIGI_BASE_URL")
    digi_user = get_required_env("DIGI_USER")
    digi_pass = get_required_env("DIGI_PASS")
    inventory_endpoint = os.getenv(env_name, default_endpoint)
    page_size = int(os.getenv("DIGI_PAGE_SIZE", "1000"))
    timeout_seconds = int(os.getenv("DIGI_TIMEOUT_SECONDS", "30"))
    auth = HTTPBasicAuth(digi_user, digi_pass)
    headers = {"Accept": "application/json", "account-filter": "all"}
    endpoint = f"{inventory_endpoint}?size={page_size}"
    all_devices: list[dict[str, Any]] = []
    page_number = 1
    log("Account filter: all")
    seen = set()
    while endpoint:
        url = build_url(base_url, endpoint)
        if urlsplit(url)[:2] != urlsplit(base_url)[:2] or url in seen:
            raise RuntimeError("Invalid or repeated pagination URL")
        seen.add(url)
        log(f"Requesting page {page_number}: {url}")
        response = requests.get(url, auth=auth, timeout=timeout_seconds, headers=headers, allow_redirects=False)
        if 300 <= response.status_code < 400:
            raise RuntimeError("Unexpected API redirect")
        response.raise_for_status()
        payload = response.json()
        devices = payload.get("list")
        if not isinstance(devices, list):
            raise RuntimeError("Unexpected API response: 'list' is not a list.")
        all_devices.extend(devices)
        log(f"Page {page_number} received. Devices in page: {len(devices)}. Total so far: {len(all_devices)}")
        endpoint = payload.get("next_uri")
        if endpoint:
            page_number += 1
            time.sleep(0.2)
    return all_devices


def fetch_inventory() -> list[dict[str, Any]]:
    return fetch_paginated("DIGI_INVENTORY_ENDPOINT", "/ws/v1/devices/inventory")


def fetch_templates() -> list[dict[str, Any]]:
    return fetch_paginated("DIGI_CONFIG_INVENTORY_ENDPOINT", "/ws/v1/configs/inventory")


def enrich_devices(devices, templates):
    index = defaultdict(dict)
    for template in templates:
        groups = template.get("groups", [])
        if not isinstance(groups, list):
            raise RuntimeError("Unexpected template groups format")
        for group in groups:
            key = (template.get("customer_id"), group, template.get("type"))
            if all(key):
                index[key][template["id"]] = template
    result = []
    for device in devices:
        key = (device.get("customer_id"), device.get("group"), device.get("type"))
        matches = list(index.get(key, {}).values()) if all(key) else []
        status = ("NO_GROUP" if not key[1] else "NO_MATCH" if not matches
                  else "MULTIPLE_MATCHES" if len(matches) > 1 else "MATCHED")
        template = matches[0] if status == "MATCHED" else {}
        actual, expected = device.get("firmware_version"), template.get("firmware_version")
        result.append({**device,
            "template_id": template.get("id"),
            "template_name": template.get("name"),
            "template_enabled": template.get("enabled"),
            "template_firmware_version": expected,
            "template_match_status": status,
            "template_firmware_match": actual == expected if actual and expected else None,
        })
    return result


def template_rows(templates):
    rows = []
    for template in templates:
        row = flatten_json(template)
        for key, value in template.items():
            if isinstance(value, list):
                row[key] = "\n".join(item if isinstance(item, str) else json.dumps(item, ensure_ascii=False) for item in value)
        row["group_count"] = len(template.get("groups", []))
        rows.append(row)
    return rows


def summary_rows(devices, templates):
    accounts = {d.get("customer_id") for d in devices + templates}
    rows = []
    for account in sorted(accounts, key=str):
        subset = [d for d in devices if d.get("customer_id") == account]
        counts = Counter(d["template_match_status"] for d in subset)
        rows.append({"customer_id": account, "devices": len(subset),
            "templates": sum(t.get("customer_id") == account for t in templates),
            "matched": counts["MATCHED"], "no_match": counts["NO_MATCH"],
            "multiple_matches": counts["MULTIPLE_MATCHES"], "no_group": counts["NO_GROUP"],
            "firmware_match": sum(d["template_firmware_match"] is True for d in subset),
            "firmware_mismatch": sum(d["template_firmware_match"] is False for d in subset),
            "firmware_unknown": sum(d["template_match_status"] == "MATCHED" and d["template_firmware_match"] is None for d in subset)})
    return rows


def groups_by_template(templates):
    rows = []
    for t in templates:
        groups = sorted(set(t.get("groups", [])))
        rows.append({"customer_id": t.get("customer_id"),
                     "template_id": t.get("id"), "template_name": t.get("name"),
                     "enabled": t.get("enabled"), "total_groups": len(groups),
                     "groups": "\n".join(groups)})
    return sorted(rows, key=lambda r: (str(r["customer_id"]), -r["total_groups"], str(r["template_id"])))


def devices_by_group(devices):
    buckets = defaultdict(list)
    for d in devices:
        buckets[(d.get("customer_id"), d.get("group") or None)].append(d)
    rows = []
    for (account, group), subset in buckets.items():
        states = Counter(str(d.get("connection_status", "")).strip().lower() for d in subset)
        online = states["connected"] + states["online"]
        offline = states["disconnected"] + states["offline"]
        matches = Counter(d["template_match_status"] for d in subset)
        rows.append({"customer_id": account, "group": group or "NO_GROUP",
                     "total_devices": len(subset), "online": online, "offline": offline,
                     "other_status": len(subset) - online - offline,
                     "with_template": matches["MATCHED"],
                     "without_template": len(subset) - matches["MATCHED"],
                     "multiple_matches": matches["MULTIPLE_MATCHES"]})
    return sorted(rows, key=lambda r: (str(r["customer_id"]), -r["total_devices"], r["group"]))


def log_customer_summary(devices: list[dict[str, Any]]) -> None:
    customer_counter = Counter(device.get("customer_id") for device in devices)
    total_devices = len(devices)
    total_customers = sum(1 for customer_id in customer_counter if customer_id is not None)
    log("=" * 70)
    log("CUSTOMER INVENTORY SUMMARY")
    log("=" * 70)
    log(f"Total devices: {total_devices:,}")
    log(f"Unique customer IDs: {total_customers}")
    for customer_id, device_count in customer_counter.most_common():
        customer_label = str(customer_id) if customer_id is not None else "Missing Customer ID"
        percentage = device_count / total_devices * 100 if total_devices else 0
        log(f"Customer ID: {customer_label} | Devices: {device_count:,} | Percentage: {percentage:.2f}%")
    log("=" * 70)


def generate_excel_report(devices: list[dict[str, Any]], templates: list[dict[str, Any]]) -> Path:
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_file = OUTPUT_DIR / f"digi_inventory_report_all_{timestamp}.xlsx"
    df = pd.DataFrame([flatten_json(device) for device in devices])
    preferred_columns = [
        "id", "customer_id", "name", "type", "ip", "public_ip", "mac",
        "serial_number", "connection_status", "health_status", "location",
        "description", "sku", "firmware_version", "firmware_status", "carrier",
        "provider", "network", "signal_strength", "signal_percent", "signal_bars",
        "iccid", "cellular_modem_id", "cellular_modem_version", "last_connect",
        "last_disconnect", "last_disconnect_reason", "last_update", "registration_date",
        "group", "template_id", "template_name", "template_enabled",
        "template_firmware_version", "template_match_status", "template_firmware_match", "maintenance_mode", "in_maintenance_window", "alerts",
        "management_uri", "channels_uri", "metrics_uri",
    ]
    existing_preferred = [column for column in preferred_columns if column in df.columns]
    remaining_columns = [column for column in df.columns if column not in existing_preferred]
    df = df[existing_preferred + sorted(remaining_columns)]
    configs = pd.DataFrame(template_rows(templates))
    first = ["id", "customer_id", "name", "type", "firmware_version", "enabled", "groups", "group_count"]
    configs = configs.reindex(columns=first + [c for c in configs.columns if c not in first])
    if "template_id" in df:
        df["template_id"] = df["template_id"].astype("Int64")
    with pd.ExcelWriter(output_file, engine="openpyxl") as writer:
        for name, frame in [("Digi Inventory", df), ("Config Templates", configs),
                            ("Summary", pd.DataFrame(summary_rows(devices, templates)))]:
            frame.to_excel(writer, sheet_name=name, index=False)
            worksheet = writer.sheets[name]
            worksheet.freeze_panes = "A2"
            worksheet.auto_filter.ref = worksheet.dimensions
            for column_cells in worksheet.columns:
                max_length = 0
                for cell in column_cells:
                    if cell.data_type == "f":
                        cell.data_type = "s"
                    if cell.value is not None:
                        max_length = max(max_length, max(map(len, str(cell.value).split("\n"))))
                    if isinstance(cell.value, str) and "\n" in cell.value:
                        from openpyxl.styles import Alignment
                        cell.alignment = Alignment(wrap_text=True, vertical="top")
                worksheet.column_dimensions[column_cells[0].column_letter].width = min(max_length + 2, 60)
        from openpyxl.worksheet.table import Table, TableStyleInfo
        from openpyxl.styles import Font, Alignment
        from openpyxl.utils import get_column_letter
        ws = writer.sheets["Summary"]
        ws.auto_filter.ref = None
        # Separate Excel tables allow independent filters in the same worksheet.
        def add_table(frame, title, table_name, start):
            ws.cell(start, 1, title).font = Font(bold=True, size=13)
            frame.to_excel(writer, sheet_name="Summary", index=False, startrow=start)
            header = start + 1
            if len(frame):
                table = Table(displayName=table_name, ref=f"A{header}:{get_column_letter(len(frame.columns))}{header + len(frame)}")
                table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
                ws.add_table(table)
            for row in ws.iter_rows(min_row=header, max_row=header + len(frame), max_col=len(frame.columns)):
                for cell in row:
                    if cell.data_type == "f":
                        cell.data_type = "s"
                    if cell.value is not None:
                        width = min(60, max(map(len, str(cell.value).split("\n"))) + 2)
                        ws.column_dimensions[cell.column_letter].width = max(ws.column_dimensions[cell.column_letter].width, width)
                    if isinstance(cell.value, str) and "\n" in cell.value:
                        cell.alignment = Alignment(wrap_text=True, vertical="top")
                        ws.row_dimensions[cell.row].height = min(409, 15 * len(cell.value.split("\n")))
            return header + len(frame) + 3
        if ws.max_row > 1:
            table = Table(displayName="CustomerSummary", ref=ws.dimensions)
            table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
            ws.add_table(table)
        start = add_table(pd.DataFrame(groups_by_template(templates), columns=["customer_id", "template_id", "template_name", "enabled", "total_groups", "groups"]), "Groups by Template", "GroupsByTemplate", ws.max_row + 3)
        add_table(pd.DataFrame(devices_by_group(devices), columns=["customer_id", "group", "total_devices", "online", "offline", "other_status", "with_template", "without_template", "multiple_matches"]), "Devices by Group", "DevicesByGroup", start)
    return output_file


def main() -> None:
    log("=" * 70)
    log("Starting Digi inventory report - ALL ACCOUNTS")
    log("=" * 70)
    devices = fetch_inventory()
    if not devices:
        log("No devices found. Excel report was not generated.")
        return
    log(f"Total devices collected: {len(devices):,}")
    log_customer_summary(devices)
    templates = fetch_templates()
    log(f"Total templates collected: {len(templates):,}")
    devices = enrich_devices(devices, templates)
    for status, count in Counter(d["template_match_status"] for d in devices).items():
        log(f"Template status: {status} | Devices: {count:,}")
    output_file = generate_excel_report(devices, templates)
    log(f"Excel report generated successfully: {output_file}")
    log("=" * 70)
    log("Digi inventory report completed successfully.")
    log("=" * 70)


if __name__ == "__main__":
    main()
