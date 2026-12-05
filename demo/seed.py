"""Seed one disposable branch database via the Django shell."""

import os
from decimal import Decimal

from django.db import connection, transaction

from payments.models import Location, PaymentGateway, Product, ProductLine, User

branch = os.environ["BRANCH_NAME"]
opening_stock = int(os.environ["DEMO_OPENING_STOCK"])
if connection.settings_dict["NAME"] not in {"dweche_stockist_demo_a", "dweche_stockist_demo_b"}:
    raise SystemExit("Use a dedicated stockist demo database.")

with transaction.atomic():
    location = Location.objects.create(name=branch, location_type=Location.LocationType.MAIN)
    User.objects.create_user(
        username="demo-staff",
        password="Stockist-demo-only-2026!",
        role=User.Role.ADMIN,
        current_location=location,
    )
    PaymentGateway.objects.create(
        name="Demo PDQ", gateway_type=PaymentGateway.GatewayType.PDQ, gateway_number="DEMO-PDQ"
    )
    product_line = ProductLine.objects.create(name="Demo catalogue")
    for code, name, quantity, price in (
        ("DEMO-001", "Demo Daily Pack", opening_stock, "1000.00"),
        ("DEMO-002", "Demo Travel Pack", 8, "600.00"),
        ("DEMO-003", "Demo Starter Pack", 12, "800.00"),
    ):
        Product.objects.create(
            prod_code=code,
            prod_name=name,
            sku=code,
            sku_name="1 pack",
            barcode=code,
            current_price=Decimal(price),
            cost_price=Decimal(price),
            current_pv=Decimal("0.00"),
            quantity=quantity,
            reorder_level=2,
            product_line=product_line,
        )

print(f"{branch}: DEMO-001 starts with {opening_stock} units. No payments recorded.")
