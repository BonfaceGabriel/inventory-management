"""Rehearse the stockist demo against the two loopback demo servers."""

import argparse
import json
from datetime import datetime
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

API = "http://127.0.0.1:8011/api/v1/"
CATALOG_TOKEN = "local-demo-catalog"


def request(path, *, token=None, data=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    body = json.dumps(data).encode() if data is not None else None
    try:
        with urlopen(Request(API + path, data=body, headers=headers), timeout=15) as response:
            return json.load(response)
    except HTTPError as error:
        detail = error.read(1024).decode(errors="replace")
        raise SystemExit(f"{path} returned HTTP {error.code}: {detail}") from None


def verify(label, actual, expected):
    if actual != expected:
        raise SystemExit(f"{label}: expected {expected!r}, got {actual!r}")
    print(f"{label}: {actual}", flush=True)


def verify_stock(branch_a_quantity):
    product = request("inventory/products/DEMO-001/?refresh=true", token=CATALOG_TOKEN)
    stock = {row["branchId"]: (row["quantity"], row["inStock"]) for row in product["stock"]}
    verify("Catalogue stock and availability", stock, {
        "branch-a": (branch_a_quantity, branch_a_quantity > 0),
        "branch-b": (3, True),
    })


def verify_totals(day, received, fulfilled):
    query = f"?start_date={day}&end_date={day}"
    receipts = request("agent/revenue/" + query, token="local-demo-bi-a")
    sales = request("agent/sales/" + query, token="local-demo-bi-a")
    verify("Branch A BI receipts (KES)", receipts["totals"]["total_revenue"], received)
    verify("Branch A BI fulfilled sales (KES)", sales["total_sales"], fulfilled)


def fulfil_sale(token, timestamp, reference, payer, amount):
    payment = request("payments/manual/", token=token, data={
        "payment_method": "PDQ",
        "reference_number": reference,
        "payer_name": payer,
        "amount": amount,
        "payment_date": timestamp,
        "created_by": "demo-staff",
    })
    path = f"transactions/{payment['transaction']['id']}/"
    request(path + "activate-issuance/", token=token, data={})
    request(path + "scan-barcode/", token=token, data={"barcode": "DEMO-001", "quantity": 2})
    request(path + "complete-issuance/", token=token, data={})
    return request(path, token=token)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--opening-only", action="store_true")
    args = parser.parse_args()
    now = datetime.now(ZoneInfo("Africa/Nairobi"))
    day = now.date().isoformat()
    for url in ("http://127.0.0.1:5173/", "http://127.0.0.1:5174/"):
        with urlopen(url, timeout=10) as response:
            verify(f"HTTP {url}", response.status, 200)
    verify_stock(4)
    verify_totals(day, "0.00", "0.00")
    if args.opening_only:
        return

    staff = request("auth/login/", data={
        "username": "demo-staff",
        "password": "Stockist-demo-only-2026!",
    })["access"]
    first = fulfil_sale(staff, now.isoformat(), "DEMO-PDQ-01", "Demo Customer One", "3000.00")
    verify("First payment status", first["status"], "PARTIALLY_FULFILLED")
    verify("First payment fulfilled (KES)", first["amount_fulfilled"], "2000.00")
    verify("First payment remaining (KES)", first["remaining_amount"], "1000.00")
    verify_stock(2)
    verify_totals(day, "3000.00", "2000.00")

    second = fulfil_sale(staff, now.isoformat(), "DEMO-PDQ-02", "Demo Customer Two", "2000.00")
    verify("Second payment status", second["status"], "FULFILLED")
    first = request(f"transactions/{first['id']}/", token=staff)
    verify("First payment still open (KES)", first["remaining_amount"], "1000.00")
    verify_stock(0)
    verify_totals(day, "5000.00", "4000.00")


if __name__ == "__main__":
    main()
