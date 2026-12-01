from __future__ import annotations

from collections import Counter

from main import fetch_inventory


def main() -> None:

    print("=" * 80)
    print("DIGI CUSTOMER INVENTORY - API TEST")
    print("=" * 80)

    devices = fetch_inventory()

    if not devices:
        print("No devices found.")
        return

    customer_counter = Counter()
    missing_customer_id = 0

    for device in devices:

        customer_id = device.get("customer_id")

        if customer_id is None:
            missing_customer_id += 1
            continue

        customer_counter[customer_id] += 1

    total_devices = len(devices)
    total_customers = len(customer_counter)

    print("\n" + "=" * 80)
    print("CUSTOMER INVENTORY SUMMARY")
    print("=" * 80)

    print(f"Total devices collected : {total_devices}")
    print(f"Unique customer IDs    : {total_customers}")
    print(f"Missing customer ID    : {missing_customer_id}")

    print("\n" + "-" * 65)

    print(
        f"{'Customer ID':<20}"
        f"{'Device Count':>15}"
        f"{'Percentage':>15}"
    )

    print("-" * 65)

    for customer_id, device_count in customer_counter.most_common():

        percentage = (device_count / total_devices) * 100

        print(
            f"{str(customer_id):<20}"
            f"{device_count:>15,}"
            f"{percentage:>14.2f}%"
        )

    if missing_customer_id:

        percentage = (missing_customer_id / total_devices) * 100

        print(
            f"{'Missing Customer ID':<20}"
            f"{missing_customer_id:>15,}"
            f"{percentage:>14.2f}%"
        )

    print("-" * 65)

    print(
        f"{'TOTAL':<20}"
        f"{total_devices:>15,}"
        f"{100:>14.2f}%"
    )

    print("\nTEST COMPLETED SUCCESSFULLY")


if __name__ == "__main__":
    main()