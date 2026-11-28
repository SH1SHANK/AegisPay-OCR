#!/usr/bin/env python3
"""
AegisPay Synthetic Financial Dataset Generator
==============================================

Generates a realistic, relational synthetic accounts-payable dataset and
corresponding invoice PDF / scanned-image documents for the AegisPay
AI-powered payment fraud detection and OCR evaluation project.

Usage:
    python generate_aegispay_dataset.py
    python generate_aegispay_dataset.py --num-invoices 3000 --num-vendors 250 --fraud-rate 0.25 --seed 42
    python generate_aegispay_dataset.py --num-invoices 2000 --no-generate-images

Outputs (under --output-dir, default AegisPay_Synthetic_Dataset/):
    data/
        Vendors.csv
        Purchase_Orders.csv
        Invoices.csv
        Invoice_Line_Items.csv
        Payments.csv
        Model_Training_Data.csv
        Ground_Truth.csv
        feature_dictionary.csv
    documents/
        pdf/
        images/
    ground_truth/
        invoice_annotations.json
    reports/
        dataset_summary.json
        fraud_distribution.csv
        data_quality_report.json
        generation_report.txt
"""

from __future__ import annotations

import argparse
import io
import json
import math
import os
import random
import sys
import time
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from PIL import Image, ImageFilter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas as rl_canvas

try:
    import fitz  # PyMuPDF
except ImportError:
    fitz = None


# ---------------------------------------------------------------------------
# Constants & Domain Dictionaries (100% Fictional Entities)
# ---------------------------------------------------------------------------

BUSINESS_CATEGORIES: dict[str, dict[str, Any]] = {
    "IT & Cloud Services": {
        "amount_range": (25000, 450000),
        "tax_rates_inr": [0.18],
        "items": [
            ("Cloud Compute Cluster Subscription", (8000, 45000)),
            ("Managed Kubernetes Support Retainer", (15000, 60000)),
            ("Enterprise API Gateway License", (12000, 50000)),
            ("Security Operations Monitoring", (18000, 75000)),
            ("Database Backup & Archival Storage", (5000, 28000)),
        ],
    },
    "Manufacturing & Parts": {
        "amount_range": (30000, 600000),
        "tax_rates_inr": [0.18, 0.28],
        "items": [
            ("Precision Machined Alloy Brackets", (450, 2400)),
            ("Industrial Hydraulic Valve Assembly", (3500, 18000)),
            ("High-Torque Stepper Motor Unit", (2200, 9500)),
            ("CNC Stamped Steel Enclosures", (850, 4200)),
            ("Thermal Sensor Module Pack", (600, 3100)),
        ],
    },
    "Logistics & Freight": {
        "amount_range": (12000, 220000),
        "tax_rates_inr": [0.05, 0.12, 0.18],
        "items": [
            ("Interstate Refrigerated Freight Haul", (12000, 55000)),
            ("Last-Mile Express Parcel Batch", (1500, 9000)),
            ("Bonded Warehouse Pallet Storage", (3000, 15000)),
            ("Customs Brokerage & Clearance Fee", (4500, 18000)),
            ("Container Drayage & Port Handling", (8000, 32000)),
        ],
    },
    "Office Supplies": {
        "amount_range": (4000, 65000),
        "tax_rates_inr": [0.12, 0.18],
        "items": [
            ("A4 Recycled Copier Paper Carton", (1200, 2800)),
            ("Ergonomic Mesh Task Chair", (4500, 14000)),
            ("Laser Toner Cartridge Multi-Pack", (2400, 7200)),
            ("Whiteboard & Conference Kit", (1800, 6500)),
            ("Desk Organizer & Stationery Bundle", (650, 2200)),
        ],
    },
    "Consulting & Legal": {
        "amount_range": (35000, 500000),
        "tax_rates_inr": [0.18],
        "items": [
            ("Regulatory Compliance Advisory Hours", (4500, 15000)),
            ("Financial Risk Audit Engagement", (25000, 110000)),
            ("Contract Drafting & IP Review", (12000, 48000)),
            ("Taxation Structuring Consultation", (18000, 65000)),
            ("Vendor Due Diligence Assessment", (15000, 52000)),
        ],
    },
    "Marketing & Media": {
        "amount_range": (15000, 280000),
        "tax_rates_inr": [0.18],
        "items": [
            ("Digital Campaign Media Spend", (15000, 85000)),
            ("Brand Collateral Print Run", (4000, 22000)),
            ("Product Explainer Video Production", (25000, 95000)),
            ("Search & Analytics Attribution Setup", (10000, 38000)),
            ("Trade Expo Booth Fabrication", (20000, 75000)),
        ],
    },
    "Facilities & Maintenance": {
        "amount_range": (8000, 150000),
        "tax_rates_inr": [0.18],
        "items": [
            ("HVAC Chiller Preventive Service", (6500, 24000)),
            ("Commercial Electrical Panel Inspection", (4500, 18000)),
            ("Campus Janitorial & Hygiene Contract", (12000, 45000)),
            ("Fire Suppression System Certification", (5500, 21000)),
            ("Backup Generator Diesel & Tuning", (3800, 14000)),
        ],
    },
    "Raw Materials": {
        "amount_range": (40000, 700000),
        "tax_rates_inr": [0.05, 0.12, 0.18],
        "items": [
            ("Cold-Rolled Steel Coil (Metric Ton)", (28000, 68000)),
            ("Industrial Grade Polymer Resin Pellets", (9500, 28000)),
            ("Electrolytic Copper Busbar Stock", (18000, 52000)),
            ("Silica Sand & Foundry Binder", (4200, 14000)),
            ("Corrugated Kraft Packaging Rolls", (3500, 11000)),
        ],
    },
}

VENDOR_PREFIXES = [
    "Apex", "BlueWave", "Crestline", "Deccan", "Emerald", "Frontier",
    "Grandeur", "Horizon", "Indus", "Jupiter", "Kaveri", "Lumina",
    "Meridian", "Northstar", "Orion", "Pinnacle", "Quantum", "Redwood",
    "Silverline", "Trident", "Unified", "Vanguard", "Westgate", "Zenith",
]
VENDOR_MIDDLES = [
    "Precision", "Global", "Systems", "Tech", "Industrial", "Logistics",
    "Dynamics", "Solutions", "Enterprises", "Components", "Advisory", "Materials",
    "Services", "Infra", "Digital", "Supply", "Networks", "Ventures",
]
VENDOR_SUFFIXES = [
    "Pvt Ltd", "LLP", "Corp", "Inc", "GmbH", "Ltd", "Solutions", "Group",
]

CITIES_BY_COUNTRY = {
    "India": ["Mumbai", "Bengaluru", "Hyderabad", "Pune", "Chennai", "Delhi", "Ahmedabad", "Kolkata"],
    "United States": ["Austin", "Chicago", "Seattle", "Boston", "San Jose", "Atlanta"],
    "Germany": ["Munich", "Frankfurt", "Hamburg", "Stuttgart", "Berlin"],
    "Singapore": ["Singapore"],
    "United Kingdom": ["London", "Manchester", "Birmingham"],
}

BANK_NAMES = [
    "Horizon Commercial Bank",
    "Meridian National Bank",
    "IndusTrust Bank",
    "Silverline Trust Bank",
    "Crestview Corporate Bank",
    "Deccan Mercantile Bank",
    "Northstar Clearing Bank",
    "Vanguard Settlement Bank",
]

CURRENCY_RATES_FROM_INR = {
    "INR": 1.0,
    "USD": 1.0 / 83.5,
    "EUR": 1.0 / 90.5,
}

BASE_FRAUD_WEIGHTS = {
    "duplicate_invoice": 180,
    "amount_manipulation": 150,
    "invoice_splitting": 120,
    "bank_manipulation": 90,
    "po_mismatch": 120,
    "other_anomalies": 90,
}

DATE_START = date(2025, 1, 1)
DATE_END = date(2026, 11, 15)

TEMPLATE_NAMES = [
    "classic_corporate",
    "modern_minimal",
    "compact_ledger",
    "executive_two_col",
    "banded_striped",
    "multipage_detailed",
]

from aegispay_ocr.schema import gstin_check_digit

BUYER_COMPANY = {
    "name": "AegisPay Technologies Pvt Ltd",
    "address": "Plot 42, Financial District, Nanakramguda, Hyderabad 500032, India",
    "tax_id": "36AABCA9999K1Z" + gstin_check_digit("36AABCA9999K1Z"),
}


# ---------------------------------------------------------------------------
# Helper Utilities
# ---------------------------------------------------------------------------

def round2(val: float) -> float:
    """Round a float to 2 decimal places."""
    return round(float(val), 2)


def allocate_fraud_counts(total_invoices: int, fraud_rate: float) -> dict[str, int]:
    """Scale fraud category counts proportionally with largest-remainder rounding."""
    n_fraud = int(round(total_invoices * fraud_rate))
    n_legit = total_invoices - n_fraud
    weight_sum = sum(BASE_FRAUD_WEIGHTS.values())

    exact = {k: (v / weight_sum) * n_fraud for k, v in BASE_FRAUD_WEIGHTS.items()}
    floored = {k: int(math.floor(val)) for k, val in exact.items()}
    remainder = n_fraud - sum(floored.values())

    # Distribute remaining slots deterministically by largest fractional part
    ranked = sorted(exact.keys(), key=lambda k: (exact[k] - floored[k], k), reverse=True)
    for k in ranked[:remainder]:
        floored[k] += 1

    counts = {"legitimate": n_legit}
    counts.update(floored)
    return counts


def make_tax_id(country: str, rng: random.Random) -> str:
    """Generate a plausible fictional tax identifier (with valid mod-36 check digit for India)."""
    if country == "India":
        state = f"{rng.randint(10, 36):02d}"
        letters = "".join(rng.choices("ABCDEFGHIJKLMNOPQRSTUVWXYZ", k=5))
        digits = f"{rng.randint(1000, 9999)}"
        suffix = rng.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
        prefix14 = f"{state}{letters}{digits}{suffix}1Z"
        return f"{prefix14}{gstin_check_digit(prefix14)}"
    if country == "United States":
        return f"US-{rng.randint(10, 99)}-{rng.randint(1000000, 9999999)}"
    if country == "Germany":
        return f"DE{rng.randint(100000000, 999999999)}"
    if country == "United Kingdom":
        return f"GB{rng.randint(100000000, 999999999)}"
    return f"SG-{rng.randint(10000000, 99999999)}X"


def make_bank_account(rng: random.Random) -> str:
    """Generate a fictional synthetic bank account number."""
    return f"AC-{rng.randint(1000, 9999)}-{rng.randint(1000, 9999)}-{rng.randint(1000, 9999)}"


def random_date(start: date, end: date, rng: random.Random) -> date:
    """Return a deterministic random date between start and end inclusive."""
    delta = (end - start).days
    if delta <= 0:
        return start
    return start + timedelta(days=rng.randint(0, delta))


_FORCE_INR_ONLY = False


def choose_currency(country: str, rng: random.Random) -> str:
    """Pick currency aligned with vendor country, keeping INR primary (~75%)."""
    if _FORCE_INR_ONLY:
        return "INR"
    if country == "India":
        return rng.choices(["INR", "USD", "EUR"], weights=[0.90, 0.06, 0.04])[0]
    if country in ("United States", "Singapore"):
        return rng.choices(["USD", "INR", "EUR"], weights=[0.75, 0.15, 0.10])[0]
    return rng.choices(["EUR", "USD", "INR"], weights=[0.75, 0.15, 0.10])[0]


def convert_from_inr(amount_inr: float, currency: str) -> float:
    """Convert an INR-denominated baseline amount into target currency."""
    return round2(amount_inr * CURRENCY_RATES_FROM_INR[currency])


def get_tax_rate(category: str, currency: str, rng: random.Random) -> float:
    """Select a realistic tax rate for the category and currency."""
    if currency == "INR":
        return rng.choice(BUSINESS_CATEGORIES[category]["tax_rates_inr"])
    if currency == "USD":
        return rng.choice([0.00, 0.07, 0.085, 0.10])
    return rng.choice([0.19, 0.20, 0.21])


# ---------------------------------------------------------------------------
# Entity Generation: Vendors & Purchase Orders
# ---------------------------------------------------------------------------

def generate_vendors(num_vendors: int, rng: random.Random) -> tuple[pd.DataFrame, dict[str, dict[str, Any]]]:
    """Generate fictional vendor master records."""
    rows: list[dict[str, Any]] = []
    vendor_map: dict[str, dict[str, Any]] = {}
    used_names: set[str] = set()
    categories = list(BUSINESS_CATEGORIES.keys())

    for i in range(1, num_vendors + 1):
        vid = f"VND-{i:04d}"
        for _ in range(50):
            name = f"{rng.choice(VENDOR_PREFIXES)} {rng.choice(VENDOR_MIDDLES)} {rng.choice(VENDOR_SUFFIXES)}"
            if name not in used_names:
                used_names.add(name)
                break
        else:
            name = f"Apex {vid} Solutions Pvt Ltd"

        country = rng.choices(
            ["India", "United States", "Germany", "Singapore", "United Kingdom"],
            weights=[0.74, 0.11, 0.06, 0.05, 0.04],
        )[0]
        city = rng.choice(CITIES_BY_COUNTRY[country])
        category = categories[(i - 1) % len(categories)] if i <= len(categories) else rng.choice(categories)

        # ~10% newer vendors registered in 2026 to test cold-start / new-vendor scenarios
        if rng.random() < 0.12:
            reg_date = random_date(date(2026, 6, 1), date(2026, 10, 25), rng)
        else:
            reg_date = random_date(date(2019, 1, 1), date(2025, 6, 1), rng)

        acct_date = reg_date + timedelta(days=rng.randint(0, 45))
        if acct_date > DATE_END:
            acct_date = reg_date

        status = rng.choices(["active", "under_review", "inactive"], weights=[0.90, 0.07, 0.03])[0]
        risk_profile = rng.choices(["low", "medium", "high"], weights=[0.65, 0.25, 0.10])[0]

        # Vendor-specific baseline activity frequency & invoice prefix
        prefix = "".join(ch for ch in name.split()[0].upper() if ch.isalpha())[:3]
        row = {
            "vendor_id": vid,
            "vendor_name": name,
            "registration_date": reg_date.isoformat(),
            "business_category": category,
            "country": country,
            "city": city,
            "tax_id": make_tax_id(country, rng),
            "bank_account": make_bank_account(rng),
            "bank_name": rng.choice(BANK_NAMES),
            "account_creation_date": acct_date.isoformat(),
            "vendor_status": status,
            "risk_profile": risk_profile,
        }
        rows.append(row)
        vendor_map[vid] = {
            **row,
            "reg_date_obj": reg_date,
            "acct_date_obj": acct_date,
            "inv_prefix": prefix,
            "inv_seq": rng.randint(100, 500),
            "template": TEMPLATE_NAMES[(i - 1) % len(TEMPLATE_NAMES)],
            "activity_weight": rng.uniform(0.4, 2.5),
            "bank_change_date": None,
            "alt_bank_account": None,
        }

    return pd.DataFrame(rows), vendor_map


def generate_purchase_orders(
    num_pos: int,
    vendor_map: dict[str, dict[str, Any]],
    rng: random.Random,
) -> tuple[pd.DataFrame, dict[str, dict[str, Any]]]:
    """Generate purchase orders linked to vendors with approval limits and delivery states."""
    rows: list[dict[str, Any]] = []
    po_map: dict[str, dict[str, Any]] = {}
    vendor_ids = list(vendor_map.keys())
    weights = [vendor_map[v]["activity_weight"] for v in vendor_ids]

    for i in range(1, num_pos + 1):
        poid = f"PO-{i:05d}"
        vid = rng.choices(vendor_ids, weights=weights)[0]
        v = vendor_map[vid]
        cat = v["business_category"]
        lo, hi = BUSINESS_CATEGORIES[cat]["amount_range"]

        po_start = max(DATE_START - timedelta(days=45), v["reg_date_obj"])
        if po_start > DATE_END - timedelta(days=10):
            po_start = v["reg_date_obj"]
        po_date = random_date(po_start, DATE_END - timedelta(days=5), rng)

        currency = choose_currency(v["country"], rng)
        base_inr = rng.uniform(lo, hi)
        approved_amount = convert_from_inr(base_inr, currency)
        # Approval limit tiers in INR equivalent
        limit_inr = rng.choice([75000, 150000, 300000, 600000, 1000000])
        approval_limit = convert_from_inr(max(limit_inr, base_inr * 1.15), currency)
        qty_ordered = rng.randint(2, 60)

        approval_status = rng.choices(
            ["approved", "partially_fulfilled", "fulfilled", "pending"],
            weights=[0.45, 0.25, 0.25, 0.05],
        )[0]
        if approval_status == "fulfilled":
            delivery_status = "delivered"
        elif approval_status == "partially_fulfilled":
            delivery_status = "partial_delivery"
        elif approval_status == "pending":
            delivery_status = "pending"
        else:
            delivery_status = rng.choices(["delivered", "partial_delivery", "in_transit"], weights=[0.5, 0.35, 0.15])[0]

        row = {
            "po_id": poid,
            "vendor_id": vid,
            "po_date": po_date.isoformat(),
            "approved_amount": approved_amount,
            "currency": currency,
            "quantity_ordered": qty_ordered,
            "approval_limit": approval_limit,
            "approval_status": approval_status,
            "delivery_status": delivery_status,
        }
        rows.append(row)
        po_map[poid] = {
            **row,
            "po_date_obj": po_date,
        }

    return pd.DataFrame(rows), po_map


# ---------------------------------------------------------------------------
# Line Items & Invoice Construction Helpers
# ---------------------------------------------------------------------------

def build_line_items_for_invoice(
    category: str,
    currency: str,
    target_subtotal: float,
    tax_rate: float,
    num_items: int,
    rng: random.Random,
    qty_cap: int | None = None,
) -> tuple[list[dict[str, Any]], float]:
    """Create realistic line items whose line_totals sum cleanly to subtotal."""
    catalog = BUSINESS_CATEGORIES[category]["items"]
    chosen = rng.choices(catalog, k=num_items)
    raw_weights = [rng.uniform(0.5, 2.0) for _ in range(num_items)]
    w_sum = sum(raw_weights)

    items: list[dict[str, Any]] = []
    running_subtotal = 0.0

    for idx, (desc, _) in enumerate(chosen):
        if idx < num_items - 1:
            target_line = round2(target_subtotal * (raw_weights[idx] / w_sum))
        else:
            target_line = round2(target_subtotal - running_subtotal)
            if target_line <= 0:
                target_line = round2(max(10.0, target_subtotal * 0.1))

        max_q = max(1, (qty_cap // num_items) if qty_cap else 12)
        qty = rng.randint(1, min(15, max(1, max_q)))
        unit_price = round2(target_line / qty)
        line_total = round2(qty * unit_price)
        running_subtotal = round2(running_subtotal + line_total)

        items.append({
            "description": desc,
            "quantity": qty,
            "unit_price": unit_price,
            "tax_rate": tax_rate,
            "line_total": line_total,
        })

    return items, running_subtotal


def next_invoice_number(vendor: dict[str, Any], inv_date: date) -> str:
    """Generate a sequential, realistic invoice number for a vendor."""
    vendor["inv_seq"] += 1
    return f"{vendor['inv_prefix']}-{inv_date.strftime('%y%m')}-{vendor['inv_seq']:04d}"


# ---------------------------------------------------------------------------
# Core Invoice & Fraud Scenario Generator
# ---------------------------------------------------------------------------

def generate_invoices_and_fraud(
    num_invoices: int,
    fraud_rate: float,
    vendor_map: dict[str, dict[str, Any]],
    po_map: dict[str, dict[str, Any]],
    rng: random.Random,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """
    Generate legitimate and fraudulent invoices, line items, and ground-truth annotations.
    Invoices are first drafted with their dates/scenarios, then sorted chronologically
    to compute strictly causal (zero-leakage) behavioural features.
    """
    counts = allocate_fraud_counts(num_invoices, fraud_rate)
    po_ids = list(po_map.keys())
    vendor_ids = list(vendor_map.keys())

    # Index POs by vendor for fast lookup
    pos_by_vendor: dict[str, list[str]] = defaultdict(list)
    for poid, po in po_map.items():
        pos_by_vendor[po["vendor_id"]].append(poid)

    drafts: list[dict[str, Any]] = []
    scenario_counter = defaultdict(int)

    def new_scenario_id(prefix: str) -> str:
        scenario_counter[prefix] += 1
        return f"SCN-{prefix}-{scenario_counter[prefix]:04d}"

    def make_legit_draft(unusual_valid: bool = False) -> dict[str, Any]:
        poid = rng.choice(po_ids)
        po = po_map[poid]
        vid = po["vendor_id"]
        v = vendor_map[vid]
        currency = po["currency"]

        inv_start = po["po_date_obj"] + timedelta(days=rng.randint(1, 35))
        inv_date = min(inv_start, DATE_END)
        if inv_date < po["po_date_obj"]:
            inv_date = po["po_date_obj"]
        due_date = inv_date + timedelta(days=rng.choice([15, 30, 45, 60]))

        # Partial or full billing against PO
        if unusual_valid:
            # Legitimate but unusual: near PO limit or rush large invoice
            fraction = rng.uniform(0.88, 0.99)
        else:
            fraction = rng.uniform(0.35, 0.95) if po["delivery_status"] == "partial_delivery" else rng.uniform(0.75, 1.0)

        tax_rate = get_tax_rate(v["business_category"], currency, rng)
        discount = round2(po["approved_amount"] * fraction * rng.choice([0.0, 0.0, 0.02, 0.05]))
        shipping = convert_from_inr(rng.choice([0.0, 0.0, 450.0, 1200.0, 2500.0]), currency)

        # Target subtotal so total_amount <= approved_amount
        raw_sub = max(100.0, (po["approved_amount"] * fraction - shipping + discount) / (1.0 + tax_rate))
        n_items = rng.randint(2, 4) if not unusual_valid else rng.randint(3, 5)
        items, subtotal = build_line_items_for_invoice(
            v["business_category"], currency, raw_sub, tax_rate, n_items, rng, qty_cap=po["quantity_ordered"]
        )
        tax_amount = round2(subtotal * tax_rate)
        total_amount = round2(subtotal + tax_amount - discount + shipping)

        # Ensure legitimate invoice does not accidentally exceed PO approved_amount
        if total_amount > po["approved_amount"]:
            scale = (po["approved_amount"] * 0.96) / max(total_amount, 1.0)
            for it in items:
                it["unit_price"] = round2(it["unit_price"] * scale)
                it["line_total"] = round2(it["quantity"] * it["unit_price"])
            subtotal = round2(sum(it["line_total"] for it in items))
            tax_amount = round2(subtotal * tax_rate)
            discount = round2(discount * scale)
            total_amount = round2(subtotal + tax_amount - discount + shipping)

        return {
            "invoice_number": next_invoice_number(v, inv_date),
            "vendor_id": vid,
            "po_id": poid,
            "invoice_date_obj": inv_date,
            "due_date_obj": due_date,
            "currency": currency,
            "subtotal": subtotal,
            "tax_rate": tax_rate,
            "tax_amount": tax_amount,
            "discount": discount,
            "shipping_cost": shipping,
            "total_amount": total_amount,
            "items": items,
            "po_exists": 1,
            "po_vendor_match": 1,
            "po_date_valid": 1,
            "quantity_mismatch": 0,
            "bank_changed": 0,
            "days_since_bank_change": np.nan,
            "dest_account": v["bank_account"],
            "is_fraud": 0,
            "fraud_type": "legitimate",
            "fraud_severity": "none",
            "manipulated_fields": [],
            "original_values": {},
            "manipulated_values": {},
            "original_draft_ref": None,
            "fraud_scenario_id": "",
            "expected_decision": "approve",
            "is_unusual_legit": unusual_valid,
            "missing_required_info": False,
            "template": v["template"],
        }

    # 1. Generate Legitimate Pool (~5% unusual-but-valid for realistic overlap)
    n_legit = counts["legitimate"]
    n_unusual_legit = max(1, int(round(n_legit * 0.05)))
    for idx in range(n_legit):
        drafts.append(make_legit_draft(unusual_valid=(idx < n_unusual_legit)))

    # Keep a reference pool of legitimate drafts to clone/reference for duplicates
    legit_pool = [d for d in drafts if not d["is_unusual_legit"]]

    # 2. Scenario 1: Duplicate Invoices
    for _ in range(counts["duplicate_invoice"]):
        base = rng.choice(legit_pool)
        scn_id = new_scenario_id("DUP")
        variant = rng.choice(["exact_number", "altered_number", "modified_amount", "delayed_repeat"])
        delay_days = rng.randint(1, 5) if variant != "delayed_repeat" else rng.randint(7, 25)
        inv_date = min(base["invoice_date_obj"] + timedelta(days=delay_days), DATE_END)
        due_date = inv_date + timedelta(days=30)

        dup = {
            **base,
            "items": [dict(it) for it in base["items"]],
            "invoice_date_obj": inv_date,
            "due_date_obj": due_date,
            "is_fraud": 1,
            "fraud_type": "duplicate_invoice",
            "fraud_severity": rng.choice(["medium", "high", "critical"]),
            "original_draft_ref": base,
            "fraud_scenario_id": scn_id,
            "expected_decision": "reject",
            "is_unusual_legit": False,
        }

        if variant == "exact_number":
            dup["manipulated_fields"] = ["invoice_date"]
            dup["original_values"] = {"invoice_number": base["invoice_number"], "invoice_date": base["invoice_date_obj"].isoformat()}
            dup["manipulated_values"] = {"invoice_number": base["invoice_number"], "invoice_date": inv_date.isoformat()}
        elif variant == "altered_number":
            new_num = f"{base['invoice_number']}-R1" if rng.random() < 0.5 else f"{base['invoice_number']}A"
            dup["invoice_number"] = new_num
            dup["manipulated_fields"] = ["invoice_number", "invoice_date"]
            dup["original_values"] = {"invoice_number": base["invoice_number"]}
            dup["manipulated_values"] = {"invoice_number": new_num}
        elif variant == "modified_amount":
            factor = rng.uniform(1.01, 1.06)
            orig_tot = base["total_amount"]
            dup["subtotal"] = round2(base["subtotal"] * factor)
            dup["tax_amount"] = round2(dup["subtotal"] * dup["tax_rate"])
            dup["total_amount"] = round2(dup["subtotal"] + dup["tax_amount"] - dup["discount"] + dup["shipping_cost"])
            dup["manipulated_fields"] = ["subtotal", "tax_amount", "total_amount"]
            dup["original_values"] = {"total_amount": orig_tot}
            dup["manipulated_values"] = {"total_amount": dup["total_amount"]}
        else:  # delayed_repeat
            dup["manipulated_fields"] = ["invoice_date"]
            dup["original_values"] = {"invoice_date": base["invoice_date_obj"].isoformat()}
            dup["manipulated_values"] = {"invoice_date": inv_date.isoformat()}

        drafts.append(dup)

    # 3. Scenario 2: Amount Manipulation
    for _ in range(counts["amount_manipulation"]):
        d = make_legit_draft()
        scn_id = new_scenario_id("AMT")
        variant = rng.choice(["inflated_subtotal", "manipulated_tax", "altered_line_price", "exceed_po", "inconsistent_total"])
        d["is_fraud"] = 1
        d["fraud_type"] = "amount_manipulation"
        d["fraud_scenario_id"] = scn_id
        d["expected_decision"] = rng.choice(["hold_and_investigate", "reject"])

        orig_sub = d["subtotal"]
        orig_tax = d["tax_amount"]
        orig_tot = d["total_amount"]

        if variant == "inflated_subtotal":
            bump = rng.uniform(1.08, 1.35)
            d["subtotal"] = round2(orig_sub * bump)
            d["tax_amount"] = round2(d["subtotal"] * d["tax_rate"])
            d["total_amount"] = round2(d["subtotal"] + d["tax_amount"] - d["discount"] + d["shipping_cost"])
            d["fraud_severity"] = "high"
            d["manipulated_fields"] = ["subtotal", "tax_amount", "total_amount"]
            d["original_values"] = {"subtotal": orig_sub, "total_amount": orig_tot}
            d["manipulated_values"] = {"subtotal": d["subtotal"], "total_amount": d["total_amount"]}
        elif variant == "manipulated_tax":
            d["tax_amount"] = round2(orig_tax * rng.uniform(1.35, 1.9))
            d["total_amount"] = round2(d["subtotal"] + d["tax_amount"] - d["discount"] + d["shipping_cost"])
            d["fraud_severity"] = "medium"
            d["manipulated_fields"] = ["tax_amount", "total_amount"]
            d["original_values"] = {"tax_amount": orig_tax, "total_amount": orig_tot}
            d["manipulated_values"] = {"tax_amount": d["tax_amount"], "total_amount": d["total_amount"]}
        elif variant == "altered_line_price":
            it = d["items"][0]
            orig_up = it["unit_price"]
            it["unit_price"] = round2(orig_up * rng.uniform(1.25, 1.75))
            it["line_total"] = round2(it["quantity"] * it["unit_price"])
            d["subtotal"] = round2(sum(x["line_total"] for x in d["items"]))
            d["tax_amount"] = round2(d["subtotal"] * d["tax_rate"])
            d["total_amount"] = round2(d["subtotal"] + d["tax_amount"] - d["discount"] + d["shipping_cost"])
            d["fraud_severity"] = "high"
            d["manipulated_fields"] = ["line_item_unit_price", "subtotal", "total_amount"]
            d["original_values"] = {"unit_price": orig_up, "total_amount": orig_tot}
            d["manipulated_values"] = {"unit_price": it["unit_price"], "total_amount": d["total_amount"]}
        elif variant == "exceed_po":
            po_amt = po_map[d["po_id"]]["approved_amount"]
            d["subtotal"] = round2((po_amt * rng.uniform(1.12, 1.40)) / (1.0 + d["tax_rate"]))
            d["tax_amount"] = round2(d["subtotal"] * d["tax_rate"])
            d["total_amount"] = round2(d["subtotal"] + d["tax_amount"] - d["discount"] + d["shipping_cost"])
            d["fraud_severity"] = "critical"
            d["manipulated_fields"] = ["subtotal", "total_amount"]
            d["original_values"] = {"total_amount": orig_tot, "po_approved_amount": po_amt}
            d["manipulated_values"] = {"total_amount": d["total_amount"]}
        else:  # inconsistent_total (total doesn't match line items)
            pad = round2(orig_tot * rng.uniform(0.06, 0.22))
            d["total_amount"] = round2(orig_tot + pad)
            d["fraud_severity"] = "high"
            d["manipulated_fields"] = ["total_amount"]
            d["original_values"] = {"total_amount": orig_tot}
            d["manipulated_values"] = {"total_amount": d["total_amount"]}

        drafts.append(d)

    # 4. Scenario 3: Invoice Splitting (groups sharing one PO & fraud_scenario_id)
    remaining_split = counts["invoice_splitting"]
    while remaining_split > 0:
        group_size = min(remaining_split, rng.choice([2, 3, 4]))
        if remaining_split - group_size == 1:
            group_size = remaining_split  # avoid orphan 1-invoice split
        remaining_split -= group_size

        poid = rng.choice(po_ids)
        po = po_map[poid]
        vid = po["vendor_id"]
        v = vendor_map[vid]
        scn_id = new_scenario_id("SPL")
        currency = po["currency"]
        limit = po["approval_limit"]
        # Target each split invoice just below approval_limit (e.g., 87% - 97% of limit)
        base_date = min(po["po_date_obj"] + timedelta(days=rng.randint(2, 20)), DATE_END - timedelta(days=4))
        tax_rate = get_tax_rate(v["business_category"], currency, rng)

        for g_idx in range(group_size):
            inv_date = min(base_date + timedelta(days=rng.randint(0, 2)), DATE_END)
            due_date = inv_date + timedelta(days=30)
            target_tot = round2(limit * rng.uniform(0.86, 0.97))
            raw_sub = round2(target_tot / (1.0 + tax_rate))
            items, subtotal = build_line_items_for_invoice(
                v["business_category"], currency, raw_sub, tax_rate, rng.randint(2, 3), rng
            )
            tax_amount = round2(subtotal * tax_rate)
            total_amount = round2(subtotal + tax_amount)

            drafts.append({
                "invoice_number": next_invoice_number(v, inv_date),
                "vendor_id": vid,
                "po_id": poid,
                "invoice_date_obj": inv_date,
                "due_date_obj": due_date,
                "currency": currency,
                "subtotal": subtotal,
                "tax_rate": tax_rate,
                "tax_amount": tax_amount,
                "discount": 0.0,
                "shipping_cost": 0.0,
                "total_amount": total_amount,
                "items": items,
                "po_exists": 1,
                "po_vendor_match": 1,
                "po_date_valid": 1,
                "quantity_mismatch": 0,
                "bank_changed": 0,
                "days_since_bank_change": np.nan,
                "dest_account": v["bank_account"],
                "is_fraud": 1,
                "fraud_type": "invoice_splitting",
                "fraud_severity": "high",
                "manipulated_fields": ["po_id", "total_amount", "invoice_date"],
                "original_values": {"approval_limit": limit, "split_group_size": group_size},
                "manipulated_values": {"total_amount": total_amount, "split_index": g_idx + 1},
                "original_draft_ref": None,
                "fraud_scenario_id": scn_id,
                "expected_decision": "hold_and_investigate",
                "is_unusual_legit": False,
                "missing_required_info": False,
                "template": v["template"],
            })

    # 5. Scenario 4: Vendor Bank Manipulation
    for _ in range(counts["bank_manipulation"]):
        d = make_legit_draft()
        v = vendor_map[d["vendor_id"]]
        scn_id = new_scenario_id("BNK")
        days_since = rng.randint(0, 6)
        fake_acct = make_bank_account(rng)
        while fake_acct == v["bank_account"]:
            fake_acct = make_bank_account(rng)

        d["is_fraud"] = 1
        d["fraud_type"] = "bank_manipulation"
        d["fraud_severity"] = rng.choice(["high", "critical"])
        d["bank_changed"] = 1
        d["days_since_bank_change"] = days_since
        d["dest_account"] = fake_acct
        d["manipulated_fields"] = ["destination_account", "vendor_bank_account_changed"]
        d["original_values"] = {"registered_account": v["bank_account"]}
        d["manipulated_values"] = {"destination_account": fake_acct, "days_since_bank_change": days_since}
        d["fraud_scenario_id"] = scn_id
        d["expected_decision"] = "hold_and_investigate"
        drafts.append(d)

    # 6. Scenario 5: Purchase-Order Mismatch
    for _ in range(counts["po_mismatch"]):
        d = make_legit_draft()
        scn_id = new_scenario_id("POM")
        variant = rng.choice(["invalid_po", "vendor_mismatch", "exceed_po_approval", "quantity_mismatch", "invalid_po_date"])
        d["is_fraud"] = 1
        d["fraud_type"] = "po_mismatch"
        d["fraud_severity"] = rng.choice(["medium", "high"])
        d["fraud_scenario_id"] = scn_id
        d["expected_decision"] = rng.choice(["manual_review", "hold_and_investigate"])

        if variant == "invalid_po":
            orig_po = d["po_id"]
            d["po_id"] = f"PO-99{rng.randint(100, 999)}"
            d["po_exists"] = 0
            d["po_vendor_match"] = 0
            d["manipulated_fields"] = ["po_id"]
            d["original_values"] = {"po_id": orig_po}
            d["manipulated_values"] = {"po_id": d["po_id"]}
        elif variant == "vendor_mismatch":
            orig_vid = d["vendor_id"]
            other_vid = rng.choice([x for x in vendor_ids if x != orig_vid])
            d["vendor_id"] = other_vid
            d["dest_account"] = vendor_map[other_vid]["bank_account"]
            d["po_vendor_match"] = 0
            d["manipulated_fields"] = ["vendor_id"]
            d["original_values"] = {"vendor_id": orig_vid}
            d["manipulated_values"] = {"vendor_id": other_vid}
        elif variant == "exceed_po_approval":
            po_amt = po_map[d["po_id"]]["approved_amount"]
            orig_tot = d["total_amount"]
            d["subtotal"] = round2((po_amt * rng.uniform(1.15, 1.45)) / (1.0 + d["tax_rate"]))
            d["tax_amount"] = round2(d["subtotal"] * d["tax_rate"])
            d["total_amount"] = round2(d["subtotal"] + d["tax_amount"])
            d["manipulated_fields"] = ["subtotal", "total_amount"]
            d["original_values"] = {"total_amount": orig_tot, "po_approved_amount": po_amt}
            d["manipulated_values"] = {"total_amount": d["total_amount"]}
        elif variant == "quantity_mismatch":
            po_qty = po_map[d["po_id"]]["quantity_ordered"]
            d["items"][0]["quantity"] = po_qty + rng.randint(5, 25)
            d["items"][0]["line_total"] = round2(d["items"][0]["quantity"] * d["items"][0]["unit_price"])
            d["subtotal"] = round2(sum(x["line_total"] for x in d["items"]))
            d["tax_amount"] = round2(d["subtotal"] * d["tax_rate"])
            d["total_amount"] = round2(d["subtotal"] + d["tax_amount"] - d["discount"] + d["shipping_cost"])
            d["quantity_mismatch"] = 1
            d["manipulated_fields"] = ["line_item_quantity", "subtotal", "total_amount"]
            d["original_values"] = {"po_quantity_ordered": po_qty}
            d["manipulated_values"] = {"invoiced_quantity": sum(x["quantity"] for x in d["items"])}
        else:  # invalid_po_date (invoice dated before PO date)
            po_dt = po_map[d["po_id"]]["po_date_obj"]
            orig_dt = d["invoice_date_obj"]
            d["invoice_date_obj"] = po_dt - timedelta(days=rng.randint(3, 20))
            d["due_date_obj"] = d["invoice_date_obj"] + timedelta(days=30)
            d["po_date_valid"] = 0
            d["manipulated_fields"] = ["invoice_date"]
            d["original_values"] = {"invoice_date": orig_dt.isoformat(), "po_date": po_dt.isoformat()}
            d["manipulated_values"] = {"invoice_date": d["invoice_date_obj"].isoformat()}

        drafts.append(d)

    # 7. Scenario 6: Other Anomalies
    new_vendors = [vid for vid, v in vendor_map.items() if v["reg_date_obj"] >= date(2026, 6, 1)]
    for _ in range(counts["other_anomalies"]):
        d = make_legit_draft()
        scn_id = new_scenario_id("ANO")
        variant = rng.choice(["large_new_vendor", "abnormal_tax", "future_date", "missing_info", "unusual_frequency"])
        d["is_fraud"] = 1
        d["fraud_type"] = "other_anomalies"
        d["fraud_severity"] = rng.choice(["low", "medium", "high"])
        d["fraud_scenario_id"] = scn_id
        d["expected_decision"] = "manual_review"

        if variant == "large_new_vendor" and new_vendors:
            nv_id = rng.choice(new_vendors)
            nv = vendor_map[nv_id]
            d["vendor_id"] = nv_id
            d["dest_account"] = nv["bank_account"]
            d["po_vendor_match"] = 1 if po_map[d["po_id"]]["vendor_id"] == nv_id else 0
            orig_tot = d["total_amount"]
            d["subtotal"] = convert_from_inr(rng.uniform(450000, 950000), d["currency"])
            d["tax_amount"] = round2(d["subtotal"] * d["tax_rate"])
            d["total_amount"] = round2(d["subtotal"] + d["tax_amount"])
            d["manipulated_fields"] = ["vendor_id", "total_amount"]
            d["original_values"] = {"total_amount": orig_tot}
            d["manipulated_values"] = {"total_amount": d["total_amount"]}
        elif variant == "abnormal_tax":
            orig_tax = d["tax_amount"]
            d["tax_rate"] = 0.42
            d["tax_amount"] = round2(d["subtotal"] * 0.42)
            d["total_amount"] = round2(d["subtotal"] + d["tax_amount"] - d["discount"] + d["shipping_cost"])
            d["manipulated_fields"] = ["tax_rate", "tax_amount", "total_amount"]
            d["original_values"] = {"tax_amount": orig_tax}
            d["manipulated_values"] = {"tax_rate": 0.42, "tax_amount": d["tax_amount"]}
        elif variant == "future_date":
            orig_dt = d["invoice_date_obj"]
            d["invoice_date_obj"] = DATE_END + timedelta(days=rng.randint(15, 60))
            d["due_date_obj"] = d["invoice_date_obj"] + timedelta(days=30)
            d["manipulated_fields"] = ["invoice_date"]
            d["original_values"] = {"invoice_date": orig_dt.isoformat()}
            d["manipulated_values"] = {"invoice_date": d["invoice_date_obj"].isoformat()}
        elif variant == "missing_info":
            d["missing_required_info"] = True
            orig_num = d["invoice_number"]
            d["invoice_number"] = ""
            d["manipulated_fields"] = ["invoice_number"]
            d["original_values"] = {"invoice_number": orig_num}
            d["manipulated_values"] = {"invoice_number": ""}
        else:  # unusual_frequency
            d["manipulated_fields"] = ["invoice_date"]
            d["original_values"] = {"note": "rapid_submission_burst"}
            d["manipulated_values"] = {"invoice_date": d["invoice_date_obj"].isoformat()}

        drafts.append(d)

    # Sort all drafts chronologically so historical behavioural features have ZERO future leakage
    drafts.sort(key=lambda x: (x["invoice_date_obj"], x["vendor_id"], x["invoice_number"]))

    # Assign deterministic sequential IDs after chronological sort
    for idx, d in enumerate(drafts, start=1):
        d["invoice_id"] = f"INV-{idx:05d}"
        d["document_id"] = f"DOC-{idx:05d}"

    # Resolve original_invoice_id links now that every draft has an invoice_id
    for d in drafts:
        ref = d.get("original_draft_ref")
        d["original_invoice_id"] = ref["invoice_id"] if ref is not None else ""

    # Compute strictly causal vendor & behavioural features + build final rows
    vendor_history: dict[str, list[dict[str, Any]]] = defaultdict(list)
    invoice_rows: list[dict[str, Any]] = []
    line_item_rows: list[dict[str, Any]] = []
    ground_truth_annotations: list[dict[str, Any]] = []
    li_counter = 0

    for d in drafts:
        vid = d["vendor_id"]
        v = vendor_map[vid]
        inv_dt = d["invoice_date_obj"]
        hist = vendor_history[vid]

        tx_count = len(hist)
        if tx_count > 0:
            hist_amounts = [h["total_amount"] for h in hist]
            avg_amt = round2(sum(hist_amounts) / tx_count)
            max_amt = round2(max(hist_amounts))
            pay_intervals = [h["payment_interval"] for h in hist if h["payment_interval"] is not None]
            avg_pay_int = round2(sum(pay_intervals) / len(pay_intervals)) if pay_intervals else np.nan
            amt_dev = round((d["total_amount"] - avg_amt) / avg_amt, 4) if avg_amt > 0 else np.nan
        else:
            avg_amt = np.nan
            max_amt = np.nan
            avg_pay_int = np.nan
            amt_dev = np.nan

        inv_7d = [h for h in hist if 0 <= (inv_dt - h["invoice_date"]).days <= 7]
        inv_30d = [h for h in hist if 0 <= (inv_dt - h["invoice_date"]).days <= 30]
        cnt_7d = len(inv_7d)
        cnt_30d = len(inv_30d)
        tot_7d = round2(sum(h["total_amount"] for h in inv_7d))

        if cnt_30d > 0:
            rate_7d = cnt_7d / 7.0
            rate_30d = cnt_30d / 30.0
            freq_change = round((rate_7d - rate_30d) / max(rate_30d, 1e-4), 4)
        else:
            freq_change = np.nan

        similar_cnt = sum(
            1 for h in hist
            if (abs(h["total_amount"] - d["total_amount"]) / max(d["total_amount"], 1.0) <= 0.02)
            or (d["invoice_number"] and h["invoice_number"] == d["invoice_number"])
        )

        near_limit_cnt = sum(
            1 for h in hist
            if 0 <= (inv_dt - h["invoice_date"]).days <= 14
            and h["po_limit"] is not None
            and 0.85 * h["po_limit"] <= h["total_amount"] <= h["po_limit"]
        )

        po_obj = po_map.get(d["po_id"])
        po_amount = po_obj["approved_amount"] if (d["po_exists"] == 1 and po_obj is not None) else np.nan
        po_diff = round2(d["total_amount"] - po_amount) if not pd.isna(po_amount) else np.nan
        po_limit = po_obj["approval_limit"] if (d["po_exists"] == 1 and po_obj is not None) else None

        vendor_age_days = max(0, (inv_dt - v["reg_date_obj"]).days)

        # Simulate payment status & amount_paid (post-payment outcome; excluded from model training)
        if d["is_fraud"] == 1 and d["expected_decision"] == "reject":
            pay_status = rng.choices(["failed", "pending", "completed"], weights=[0.55, 0.30, 0.15])[0]
        elif d["is_fraud"] == 1 and d["expected_decision"] == "hold_and_investigate":
            pay_status = rng.choices(["pending", "completed", "failed"], weights=[0.55, 0.25, 0.20])[0]
        else:
            pay_status = rng.choices(["completed", "partial", "pending", "failed"], weights=[0.74, 0.12, 0.11, 0.03])[0]

        if pay_status == "completed":
            amount_paid = d["total_amount"]
            pay_interval = rng.randint(5, 45)
        elif pay_status == "partial":
            amount_paid = round2(d["total_amount"] * rng.uniform(0.3, 0.8))
            pay_interval = rng.randint(10, 40)
        else:
            amount_paid = 0.0
            pay_interval = None

        outstanding_amount = round2(max(0.0, d["total_amount"] - amount_paid))

        inv_row = {
            "invoice_id": d["invoice_id"],
            "invoice_number": d["invoice_number"],
            "vendor_id": vid,
            "po_id": d["po_id"] if d["po_exists"] == 1 else d["po_id"],
            "document_id": d["document_id"],
            "invoice_date": inv_dt.isoformat(),
            "due_date": d["due_date_obj"].isoformat(),
            "currency": d["currency"],
            "subtotal": d["subtotal"],
            "tax_rate": d["tax_rate"],
            "tax_amount": d["tax_amount"],
            "discount": d["discount"],
            "shipping_cost": d["shipping_cost"],
            "total_amount": d["total_amount"],
            "amount_paid": amount_paid,
            "outstanding_amount": outstanding_amount,
            "vendor_age_days": vendor_age_days,
            "vendor_transaction_count": tx_count,
            "vendor_avg_invoice_amount": avg_amt,
            "vendor_max_invoice_amount": max_amt,
            "vendor_avg_payment_interval": avg_pay_int,
            "vendor_bank_account_changed": d["bank_changed"],
            "days_since_bank_change": d["days_since_bank_change"],
            "po_exists": d["po_exists"],
            "po_amount": po_amount,
            "po_invoice_amount_difference": po_diff,
            "po_vendor_match": d["po_vendor_match"],
            "po_date_valid": d["po_date_valid"],
            "quantity_mismatch": d["quantity_mismatch"],
            "invoices_from_vendor_7d": cnt_7d,
            "invoices_from_vendor_30d": cnt_30d,
            "total_vendor_amount_7d": tot_7d,
            "payment_frequency_change": freq_change,
            "amount_deviation_from_vendor_avg": amt_dev,
            "similar_invoice_count": similar_cnt,
            "invoices_near_approval_limit": near_limit_cnt,
            "is_fraud": d["is_fraud"],
            "fraud_type": d["fraud_type"],
            "fraud_severity": d["fraud_severity"],
            "manipulated_fields": ";".join(d["manipulated_fields"]),
            "original_invoice_id": d["original_invoice_id"],
            "fraud_scenario_id": d["fraud_scenario_id"],
            "expected_decision": d["expected_decision"],
            # Internal metadata (stripped before saving CSVs)
            "_pay_status": pay_status,
            "_pay_interval": pay_interval,
            "_dest_account": d["dest_account"],
            "_reg_account": v["bank_account"],
            "_template": d["template"],
        }
        invoice_rows.append(inv_row)

        for it in d["items"]:
            li_counter += 1
            line_item_rows.append({
                "line_item_id": f"LI-{li_counter:06d}",
                "invoice_id": d["invoice_id"],
                "description": it["description"],
                "quantity": it["quantity"],
                "unit_price": it["unit_price"],
                "tax_rate": it["tax_rate"],
                "line_total": it["line_total"],
            })

        ground_truth_annotations.append({
            "document_id": d["document_id"],
            "invoice_id": d["invoice_id"],
            "original_invoice_id": d["original_invoice_id"] or None,
            "is_fraud": bool(d["is_fraud"]),
            "fraud_type": d["fraud_type"],
            "fraud_severity": d["fraud_severity"],
            "manipulated_fields": d["manipulated_fields"],
            "original_values": d["original_values"],
            "manipulated_values": d["manipulated_values"],
            "expected_decision": d["expected_decision"],
            "fraud_scenario_id": d["fraud_scenario_id"] or None,
        })

        # Append to causal history AFTER processing this invoice
        vendor_history[vid].append({
            "invoice_date": inv_dt,
            "invoice_number": d["invoice_number"],
            "total_amount": d["total_amount"],
            "payment_interval": pay_interval if pay_status == "completed" else None,
            "po_limit": po_limit,
        })

    return invoice_rows, line_item_rows, ground_truth_annotations


def generate_payments(invoice_rows: list[dict[str, Any]], rng: random.Random) -> pd.DataFrame:
    """Generate payment records corresponding to non-pending or partially/fully settled invoices."""
    pay_rows: list[dict[str, Any]] = []
    pay_idx = 0

    for inv in invoice_rows:
        status = inv["_pay_status"]
        # Leave ~10% of invoices without a payment record yet (purely unpaid/unscheduled)
        if status == "pending" and rng.random() < 0.45:
            continue

        pay_idx += 1
        inv_dt = date.fromisoformat(inv["invoice_date"])
        offset = inv["_pay_interval"] if inv["_pay_interval"] is not None else rng.randint(2, 20)
        pay_dt = inv_dt + timedelta(days=offset)

        is_suspicious = 1 if (
            inv["_dest_account"] != inv["_reg_account"]
            or (inv["is_fraud"] == 1 and inv["fraud_type"] in ("bank_manipulation", "duplicate_invoice"))
        ) else 0

        pay_rows.append({
            "payment_id": f"PAY-{pay_idx:05d}",
            "invoice_id": inv["invoice_id"],
            "vendor_id": inv["vendor_id"],
            "payment_date": pay_dt.isoformat(),
            "payment_amount": inv["amount_paid"] if status in ("completed", "partial") else inv["total_amount"],
            "destination_account": inv["_dest_account"],
            "registered_account": inv["_reg_account"],
            "payment_status": status,
            "is_suspicious": is_suspicious,
        })

    return pd.DataFrame(pay_rows)


# ---------------------------------------------------------------------------
# Feature Dictionary & Data-Leakage-Safe Training Dataset
# ---------------------------------------------------------------------------

FEATURE_DICTIONARY_SPEC: list[tuple[str, str, str, str, bool]] = [
    ("invoice_id", "string", "Unique invoice identifier", "identifier", False),
    ("invoice_number", "string", "Vendor-issued invoice number", "identifier", False),
    ("vendor_id", "string", "Foreign key to Vendors.csv", "identifier", False),
    ("po_id", "string", "Foreign key to Purchase_Orders.csv", "identifier", False),
    ("document_id", "string", "Linked PDF/image document identifier", "identifier", False),
    ("invoice_date", "date", "Date invoice was issued", "identifier", False),
    ("due_date", "date", "Payment due date", "identifier", False),
    ("currency", "categorical", "ISO currency code (INR, USD, EUR)", "pre_payment", True),
    ("subtotal", "float", "Sum of line items before tax and adjustments", "pre_payment", True),
    ("tax_rate", "float", "Applied tax rate", "pre_payment", True),
    ("tax_amount", "float", "Total tax amount billed", "pre_payment", True),
    ("discount", "float", "Discount applied on invoice", "pre_payment", True),
    ("shipping_cost", "float", "Freight or shipping charge", "pre_payment", True),
    ("total_amount", "float", "Final billed invoice total", "pre_payment", True),
    ("amount_paid", "float", "Post-payment settled amount (excluded to prevent leakage)", "post_payment", False),
    ("outstanding_amount", "float", "Remaining unpaid balance (excluded to prevent leakage)", "post_payment", False),
    ("vendor_age_days", "integer", "Days since vendor registration at invoice_date", "pre_payment", True),
    ("vendor_transaction_count", "integer", "Count of prior invoices from vendor", "pre_payment", True),
    ("vendor_avg_invoice_amount", "float", "Mean prior invoice total for vendor (NaN if new)", "pre_payment", True),
    ("vendor_max_invoice_amount", "float", "Max prior invoice total for vendor (NaN if new)", "pre_payment", True),
    ("vendor_avg_payment_interval", "float", "Mean prior days-to-pay for vendor (NaN if none)", "pre_payment", True),
    ("vendor_bank_account_changed", "binary", "1 if bank account changed shortly before invoice", "pre_payment", True),
    ("days_since_bank_change", "float", "Days since bank account change (NaN if unchanged)", "pre_payment", True),
    ("po_exists", "binary", "1 if referenced PO exists in Purchase_Orders.csv", "pre_payment", True),
    ("po_amount", "float", "Approved PO amount (NaN if PO missing)", "pre_payment", True),
    ("po_invoice_amount_difference", "float", "total_amount minus po_amount", "pre_payment", True),
    ("po_vendor_match", "binary", "1 if invoice vendor matches PO vendor", "pre_payment", True),
    ("po_date_valid", "binary", "1 if invoice_date >= po_date", "pre_payment", True),
    ("quantity_mismatch", "binary", "1 if invoiced quantity exceeds PO quantity", "pre_payment", True),
    ("invoices_from_vendor_7d", "integer", "Prior vendor invoices in past 7 days", "pre_payment", True),
    ("invoices_from_vendor_30d", "integer", "Prior vendor invoices in past 30 days", "pre_payment", True),
    ("total_vendor_amount_7d", "float", "Cumulative prior vendor amount in past 7 days", "pre_payment", True),
    ("payment_frequency_change", "float", "Relative change in 7d vs 30d invoice frequency", "pre_payment", True),
    ("amount_deviation_from_vendor_avg", "float", "Relative deviation from vendor historical mean", "pre_payment", True),
    ("similar_invoice_count", "integer", "Prior vendor invoices with same number or ~amount", "pre_payment", True),
    ("invoices_near_approval_limit", "integer", "Recent vendor invoices at 85%-100% of PO limit", "pre_payment", True),
    ("is_fraud", "binary", "Ground-truth fraud indicator (0=legit, 1=fraud)", "ground_truth", False),
    ("fraud_type", "categorical", "Ground-truth fraud scenario category", "ground_truth", False),
    ("fraud_severity", "categorical", "Ground-truth severity level", "ground_truth", False),
    ("manipulated_fields", "string", "Semicolon-delimited list of manipulated fields", "ground_truth", False),
    ("original_invoice_id", "string", "Original invoice_id for duplicate/split references", "ground_truth", False),
    ("fraud_scenario_id", "string", "Shared scenario ID linking related fraud records", "ground_truth", False),
    ("expected_decision", "categorical", "Expected AegisPay workflow decision", "ground_truth", False),
]


def build_feature_dictionary() -> pd.DataFrame:
    """Create feature_dictionary.csv documenting leakage-free training permissions."""
    return pd.DataFrame(
        [
            {
                "feature_name": name,
                "dataset": "Invoices.csv",
                "data_type": dtype,
                "description": desc,
                "availability": avail,
                "permitted_for_training": permitted,
            }
            for name, dtype, desc, avail, permitted in FEATURE_DICTIONARY_SPEC
        ]
    )


# ---------------------------------------------------------------------------
# Invoice PDF & Scanned Image Generation (6 Distinct Templates)
# ---------------------------------------------------------------------------

def format_inv_date(iso_dt: str, template: str) -> str:
    """Format invoice date differently across templates for OCR diversity."""
    dt = date.fromisoformat(iso_dt)
    if template == "classic_corporate":
        return dt.strftime("%Y-%m-%d")
    if template == "modern_minimal":
        return dt.strftime("%d/%m/%Y")
    if template == "compact_ledger":
        return dt.strftime("%d-%b-%Y")
    if template == "executive_two_col":
        return dt.strftime("%m/%d/%Y")
    if template == "banded_striped":
        return dt.strftime("%d.%m.%Y")
    return dt.strftime("%B %d, %Y")


def render_invoice_pdf(
    inv: dict[str, Any],
    vendor: dict[str, Any],
    items: list[dict[str, Any]],
    pdf_path: Path,
) -> str:
    """Render a structured invoice PDF using one of 6 ReportLab templates."""
    template = inv["_template"]
    if len(items) >= 5:
        template = "multipage_detailed"

    c = rl_canvas.Canvas(str(pdf_path), pagesize=A4)
    w, h = A4
    margin = 18 * mm

    font_main = {
        "classic_corporate": "Helvetica",
        "modern_minimal": "Helvetica",
        "compact_ledger": "Courier",
        "executive_two_col": "Times-Roman",
        "banded_striped": "Helvetica",
        "multipage_detailed": "Helvetica",
    }[template]
    font_bold = {
        "classic_corporate": "Helvetica-Bold",
        "modern_minimal": "Helvetica-Bold",
        "compact_ledger": "Courier-Bold",
        "executive_two_col": "Times-Bold",
        "banded_striped": "Helvetica-Bold",
        "multipage_detailed": "Helvetica-Bold",
    }[template]

    accent = {
        "classic_corporate": colors.HexColor("#1E3A5F"),
        "modern_minimal": colors.HexColor("#0F766E"),
        "compact_ledger": colors.HexColor("#334155"),
        "executive_two_col": colors.HexColor("#4C1D95"),
        "banded_striped": colors.HexColor("#9A3412"),
        "multipage_detailed": colors.HexColor("#1D4ED8"),
    }[template]

    def draw_header(page_num: int) -> float:
        y = h - margin
        if template == "modern_minimal":
            c.setFillColor(accent)
            c.rect(0, h - 24 * mm, w, 24 * mm, fill=1, stroke=0)
            c.setFillColor(colors.white)
            c.setFont(font_bold, 16)
            c.drawString(margin, h - 14 * mm, vendor["vendor_name"])
            c.setFont(font_main, 9)
            c.drawRightString(w - margin, h - 14 * mm, f"INVOICE  #{inv['invoice_number'] or 'N/A'}")
            c.setFillColor(colors.black)
            y = h - 32 * mm
        else:
            c.setFillColor(accent)
            c.setFont(font_bold, 15)
            c.drawString(margin, y, vendor["vendor_name"])
            c.setFont(font_bold, 13)
            c.drawRightString(w - margin, y, "TAX INVOICE")
            c.setFillColor(colors.black)
            y -= 6 * mm
            c.setFont(font_main, 8.5)
            c.drawString(margin, y, f"{vendor['city']}, {vendor['country']} | Tax ID: {vendor['tax_id']}")
            c.drawRightString(w - margin, y, f"Page {page_num}")
            y -= 4 * mm
            c.setStrokeColor(accent)
            c.setLineWidth(1.2)
            c.line(margin, y, w - margin, y)
            y -= 7 * mm

        if page_num == 1:
            c.setFont(font_bold, 9)
            c.drawString(margin, y, "Bill To:")
            c.drawString(w / 2 + 5 * mm, y, "Invoice Details:")
            y -= 4.5 * mm
            c.setFont(font_main, 8.5)
            c.drawString(margin, y, BUYER_COMPANY["name"])
            c.drawString(w / 2 + 5 * mm, y, f"Invoice ID: {inv['invoice_id']} | Doc: {inv['document_id']}")
            y -= 4 * mm
            c.drawString(margin, y, BUYER_COMPANY["address"][:52])
            c.drawString(w / 2 + 5 * mm, y, f"Invoice No: {inv['invoice_number'] or 'MISSING'}")
            y -= 4 * mm
            c.drawString(margin, y, f"Buyer Tax ID: {BUYER_COMPANY['tax_id']}")
            c.drawString(w / 2 + 5 * mm, y, f"PO Reference: {inv['po_id']}")
            y -= 4 * mm
            c.drawString(margin, y, f"Remit To: {inv['_dest_account']} ({vendor['bank_name']})")
            c.drawString(w / 2 + 5 * mm, y, f"Date: {format_inv_date(inv['invoice_date'], template)}  |  Due: {format_inv_date(inv['due_date'], template)}")
            y -= 8 * mm
        return y

    y = draw_header(1)

    # Table Header
    def draw_table_header(curr_y: float) -> float:
        c.setFillColor(accent)
        c.rect(margin, curr_y - 5 * mm, w - 2 * margin, 6.5 * mm, fill=1, stroke=0)
        c.setFillColor(colors.white)
        c.setFont(font_bold, 8.5)
        c.drawString(margin + 2 * mm, curr_y - 3.5 * mm, "Description")
        c.drawRightString(margin + 108 * mm, curr_y - 3.5 * mm, "Qty")
        c.drawRightString(margin + 135 * mm, curr_y - 3.5 * mm, "Unit Price")
        c.drawRightString(w - margin - 2 * mm, curr_y - 3.5 * mm, f"Line Total ({inv['currency']})")
        c.setFillColor(colors.black)
        return curr_y - 8 * mm

    y = draw_table_header(y)
    page_num = 1

    # For multipage_detailed, force a page break after 2 items so we exercise multipage rendering
    split_idx = 2 if (template == "multipage_detailed" and len(items) >= 4) else None

    for idx, it in enumerate(items):
        if (split_idx is not None and idx == split_idx) or y < 55 * mm:
            c.setFont(font_main, 8)
            c.drawRightString(w - margin, 15 * mm, "Continued on next page...")
            c.showPage()
            page_num += 1
            y = draw_header(page_num)
            y = draw_table_header(y)

        if template == "banded_striped" and idx % 2 == 1:
            c.setFillColor(colors.HexColor("#F8FAFC"))
            c.rect(margin, y - 2 * mm, w - 2 * margin, 6 * mm, fill=1, stroke=0)
            c.setFillColor(colors.black)

        c.setFont(font_main, 8.5)
        c.drawString(margin + 2 * mm, y, it["description"][:48])
        c.drawRightString(margin + 108 * mm, y, str(it["quantity"]))
        c.drawRightString(margin + 135 * mm, y, f"{it['unit_price']:,.2f}")
        c.drawRightString(w - margin - 2 * mm, y, f"{it['line_total']:,.2f}")
        y -= 6 * mm

    # Summary Block
    y -= 4 * mm
    c.setStrokeColor(colors.grey)
    c.line(w / 2, y, w - margin, y)
    y -= 6 * mm

    summary_lines = [
        ("Subtotal", f"{inv['currency']} {inv['subtotal']:,.2f}"),
        (f"Tax ({inv['tax_rate'] * 100:.1f}%)", f"{inv['currency']} {inv['tax_amount']:,.2f}"),
        ("Discount", f"-{inv['currency']} {inv['discount']:,.2f}"),
        ("Shipping", f"{inv['currency']} {inv['shipping_cost']:,.2f}"),
    ]
    c.setFont(font_main, 9)
    for label, val_str in summary_lines:
        c.drawString(w / 2 + 5 * mm, y, label)
        c.drawRightString(w - margin - 2 * mm, y, val_str)
        y -= 5 * mm

    c.setFont(font_bold, 10.5)
    c.setFillColor(accent)
    c.drawString(w / 2 + 5 * mm, y - 1 * mm, "TOTAL AMOUNT")
    c.drawRightString(w - margin - 2 * mm, y - 1 * mm, f"{inv['currency']} {inv['total_amount']:,.2f}")
    c.setFillColor(colors.black)

    c.save()
    return template


def _degrade_page_to_png(page: Any, img_path: Path, rng_np: np.random.Generator) -> None:
    """Render one PyMuPDF page into a scanned-style grayscale PNG with noise and artifacts."""
    pix = page.get_pixmap(dpi=130)
    img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples).convert("L")

    # Subtle rotation
    angle = float(rng_np.uniform(-1.8, 1.8))
    img = img.rotate(angle, resample=Image.Resampling.BILINEAR, expand=False, fillcolor=255)

    # Mild blur
    img = img.filter(ImageFilter.GaussianBlur(radius=float(rng_np.uniform(0.3, 0.7))))

    # Scanning Gaussian noise
    arr = np.array(img, dtype=np.float32)
    noise = rng_np.normal(0.0, 5.5, size=arr.shape)
    arr = np.clip(arr + noise, 0, 255).astype(np.uint8)
    img = Image.fromarray(arr, mode="L")

    # JPEG compression pass then save as PNG
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=int(rng_np.integers(68, 86)))
    buf.seek(0)
    Image.open(buf).save(str(img_path), format="PNG")


def render_scanned_image(
    pdf_path: Path,
    img_path: Path,
    rng_np: np.random.Generator,
    all_pages: bool = False,
) -> list[dict[str, Any]]:
    """Convert PDF page(s) to scanned-style grayscale PNG(s) and return page manifest records."""
    if fitz is None:
        return []
    rendered: list[dict[str, Any]] = []
    doc = fitz.open(str(pdf_path))
    try:
        page_count = len(doc)
        if not all_pages:
            _degrade_page_to_png(doc[0], img_path, rng_np)
            rendered.append(
                {
                    "page_number": 1,
                    "page_count": page_count,
                    "image_name": img_path.name,
                }
            )
        else:
            stem = img_path.stem
            suffix = img_path.suffix or ".png"
            for page_idx in range(page_count):
                out_path = img_path.with_name(f"{stem}_p{page_idx + 1}{suffix}")
                _degrade_page_to_png(doc[page_idx], out_path, rng_np)
                rendered.append(
                    {
                        "page_number": page_idx + 1,
                        "page_count": page_count,
                        "image_name": out_path.name,
                    }
                )
    finally:
        doc.close()
    return rendered


# ---------------------------------------------------------------------------
# Automated Validation & Reporting
# ---------------------------------------------------------------------------

def run_validation_checks(
    vendors_df: pd.DataFrame,
    pos_df: pd.DataFrame,
    invoices_df: pd.DataFrame,
    line_items_df: pd.DataFrame,
    payments_df: pd.DataFrame,
    train_df: pd.DataFrame,
    gt_annotations: list[dict[str, Any]],
    expected_counts: dict[str, int],
    pdf_dir: Path,
    generate_pdfs: bool,
) -> dict[str, Any]:
    """Run automated relational, arithmetic, leakage, and PDF consistency checks."""
    checks: dict[str, Any] = {}

    # 1. Unique IDs & counts
    checks["unique_invoice_ids"] = bool(invoices_df["invoice_id"].is_unique)
    checks["invoice_count_matches"] = bool(len(invoices_df) == sum(expected_counts.values()))

    # 2. Valid vendor references
    vendor_set = set(vendors_df["vendor_id"])
    checks["valid_vendor_refs_invoices"] = bool(set(invoices_df["vendor_id"]).issubset(vendor_set))
    checks["valid_vendor_refs_pos"] = bool(set(pos_df["vendor_id"]).issubset(vendor_set))

    # 3. Valid PO references where po_exists == 1
    po_set = set(pos_df["po_id"])
    existing_po_invs = invoices_df[invoices_df["po_exists"] == 1]
    checks["valid_po_refs"] = bool(set(existing_po_invs["po_id"]).issubset(po_set))

    # 4. Valid invoice-to-payment relationships
    inv_set = set(invoices_df["invoice_id"])
    checks["valid_payment_invoice_refs"] = bool(set(payments_df["invoice_id"]).issubset(inv_set))

    # 5. Arithmetic check for legitimate invoices
    legit = invoices_df[invoices_df["is_fraud"] == 0]
    calc_total = (legit["subtotal"] + legit["tax_amount"] - legit["discount"] + legit["shipping_cost"]).round(2)
    max_arith_diff = float((legit["total_amount"] - calc_total).abs().max()) if len(legit) else 0.0
    checks["legit_arithmetic_valid"] = bool(max_arith_diff <= 0.05)

    # 6. Intentional arithmetic inconsistencies for amount_manipulation
    amt_fraud = invoices_df[invoices_df["fraud_type"] == "amount_manipulation"]
    checks["amount_manipulation_present"] = bool(len(amt_fraud) == expected_counts["amount_manipulation"])

    # 7. Valid date sequences for legitimate invoices
    legit_dates_ok = (pd.to_datetime(legit["due_date"]) >= pd.to_datetime(legit["invoice_date"])).all()
    checks["legit_date_sequences_valid"] = bool(legit_dates_ok)

    # 8. Valid currency codes
    checks["valid_currencies"] = bool(set(invoices_df["currency"]).issubset({"INR", "USD", "EUR"}))

    # 9. Fraud category distribution
    actual_dist = invoices_df["fraud_type"].value_counts().to_dict()
    checks["fraud_distribution_exact"] = all(actual_dist.get(k, 0) == v for k, v in expected_counts.items())

    # 10. Data leakage check on Model_Training_Data.csv
    forbidden = {
        "is_fraud", "fraud_type", "fraud_severity", "manipulated_fields",
        "original_invoice_id", "fraud_scenario_id", "expected_decision",
        "amount_paid", "outstanding_amount",
        "invoice_id", "invoice_number", "vendor_id", "po_id", "document_id",
        "invoice_date", "due_date",
    }
    leaked_cols = sorted(forbidden.intersection(set(train_df.columns)))
    checks["zero_data_leakage_in_training_set"] = (len(leaked_cols) == 0)
    checks["leaked_columns_found"] = leaked_cols

    # 11. Ground-truth annotation consistency
    checks["ground_truth_count_matches"] = (len(gt_annotations) == len(invoices_df))

    # 12. Sample PDF text consistency check (verify up to 20 PDFs including fraud)
    pdf_verified = 0
    pdf_mismatches = 0
    if generate_pdfs and fitz is not None:
        sample_df = pd.concat([
            invoices_df[invoices_df["is_fraud"] == 0].head(10),
            invoices_df[invoices_df["is_fraud"] == 1].head(10),
        ])
        for _, row in sample_df.iterrows():
            p = pdf_dir / f"{row['document_id']}.pdf"
            if p.exists():
                doc = fitz.open(str(p))
                text = "\n".join(page.get_text() for page in doc)
                doc.close()
                expected_tot = f"{row['total_amount']:,.2f}"
                if row["invoice_id"] in text and expected_tot in text:
                    pdf_verified += 1
                else:
                    pdf_mismatches += 1
    checks["sample_pdfs_verified"] = pdf_verified
    checks["sample_pdf_mismatches"] = pdf_mismatches

    checks["all_passed"] = all([
        checks["unique_invoice_ids"],
        checks["invoice_count_matches"],
        checks["valid_vendor_refs_invoices"],
        checks["valid_vendor_refs_pos"],
        checks["valid_po_refs"],
        checks["valid_payment_invoice_refs"],
        checks["legit_arithmetic_valid"],
        checks["legit_date_sequences_valid"],
        checks["valid_currencies"],
        checks["fraud_distribution_exact"],
        checks["zero_data_leakage_in_training_set"],
        checks["ground_truth_count_matches"],
        checks["sample_pdf_mismatches"] == 0,
    ])
    return checks


# ---------------------------------------------------------------------------
# Main Orchestrator
# ---------------------------------------------------------------------------

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="AegisPay Synthetic Financial Dataset Generator")
    parser.add_argument("--num-invoices", type=int, default=3000, help="Number of invoices (2000-5000, default: 3000)")
    parser.add_argument("--num-vendors", type=int, default=250, help="Number of vendors (default: 250)")
    parser.add_argument("--fraud-rate", type=float, default=0.25, help="Fraud proportion (default: 0.25)")
    parser.add_argument("--seed", type=int, default=42, help="Random seed for reproducibility (default: 42)")
    parser.add_argument("--dataset-version", choices=["v1", "v2"], default="v1", help="Dataset version: v1 (page-1 PNG) or v2 (all-page PNGs + page_manifest.csv)")
    parser.add_argument("--all-pages", action=argparse.BooleanOptionalAction, default=None, help="Render scanned PNG for every PDF page (default: True for v2, False for v1)")
    parser.add_argument("--output-dir", type=str, default=None, help="Output root directory (defaults to AegisPay_Synthetic_Dataset or _v2)")
    parser.add_argument("--generate-pdfs", action=argparse.BooleanOptionalAction, default=True, help="Generate invoice PDFs")
    parser.add_argument("--generate-images", action=argparse.BooleanOptionalAction, default=True, help="Generate scanned-style PNG images")
    parser.add_argument("--inr-only", action="store_true", help="Force all generated invoices to use INR currency")
    return parser.parse_args()


def main() -> None:
    global _FORCE_INR_ONLY
    t0 = time.time()
    args = parse_args()
    _FORCE_INR_ONLY = bool(args.inr_only)
    all_pages = (args.dataset_version == "v2") if args.all_pages is None else bool(args.all_pages)
    if args.output_dir is None:
        args.output_dir = (
            "AegisPay_Synthetic_Dataset_v2"
            if args.dataset_version == "v2"
            else "AegisPay_Synthetic_Dataset"
        )

    if not (100 <= args.num_invoices <= 5000):
        print(f"ERROR: --num-invoices must be between 100 and 5000 (got {args.num_invoices})", file=sys.stderr)
        sys.exit(1)
    if not (0.05 <= args.fraud_rate <= 0.60):
        print(f"ERROR: --fraud-rate must be between 0.05 and 0.60 (got {args.fraud_rate})", file=sys.stderr)
        sys.exit(1)

    rng = random.Random(args.seed)
    np_rng = np.random.default_rng(args.seed)

    out_root = Path(args.output_dir)
    data_dir = out_root / "data"
    pdf_dir = out_root / "documents" / "pdf"
    img_dir = out_root / "documents" / "images"
    gt_dir = out_root / "ground_truth"
    rep_dir = out_root / "reports"
    for d in (data_dir, pdf_dir, img_dir, gt_dir, rep_dir):
        d.mkdir(parents=True, exist_ok=True)

    print(f"[AegisPay] Generating dataset: invoices={args.num_invoices}, vendors={args.num_vendors}, fraud_rate={args.fraud_rate:.0%}, seed={args.seed}")

    # 1. Vendors & Purchase Orders
    vendors_df, vendor_map = generate_vendors(args.num_vendors, rng)
    num_pos = max(2000, int(round(args.num_invoices * 0.8)))
    pos_df, po_map = generate_purchase_orders(num_pos, vendor_map, rng)

    # 2. Invoices, Line Items, Ground Truth
    expected_counts = allocate_fraud_counts(args.num_invoices, args.fraud_rate)
    invoice_rows, line_item_rows, gt_annotations = generate_invoices_and_fraud(
        args.num_invoices, args.fraud_rate, vendor_map, po_map, rng
    )
    payments_df = generate_payments(invoice_rows, rng)

    # Group line items by invoice_id for PDF rendering
    items_by_inv: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for li in line_item_rows:
        items_by_inv[li["invoice_id"]].append(li)

    # 3. Document Generation (PDFs + optional Scanned Images)
    template_counts: dict[str, int] = defaultdict(int)
    page_manifest_rows: list[dict[str, Any]] = []
    if args.generate_pdfs:
        print(f"[AegisPay] Rendering {len(invoice_rows)} invoice PDFs (and scanned images={args.generate_images}, all_pages={all_pages})...")
        for idx, inv in enumerate(invoice_rows, start=1):
            pdf_path = pdf_dir / f"{inv['document_id']}.pdf"
            tmpl = render_invoice_pdf(inv, vendor_map[inv["vendor_id"]], items_by_inv[inv["invoice_id"]], pdf_path)
            template_counts[tmpl] += 1
            if args.generate_images:
                img_path = img_dir / f"{inv['document_id']}.png"
                rendered_pages = render_scanned_image(pdf_path, img_path, np_rng, all_pages=all_pages)
                for rp in rendered_pages:
                    page_manifest_rows.append(
                        {
                            "document_id": inv["document_id"],
                            "invoice_id": inv["invoice_id"],
                            "page_number": rp["page_number"],
                            "page_count": rp["page_count"],
                            "layout": tmpl,
                            "pdf_relpath": f"documents/pdf/{inv['document_id']}.pdf",
                            "image_relpath": f"documents/images/{rp['image_name']}",
                        }
                    )
            if idx % 500 == 0:
                print(f"  ... rendered {idx}/{len(invoice_rows)} documents ({time.time() - t0:.1f}s)")
        if page_manifest_rows:
            pd.DataFrame(page_manifest_rows).to_csv(out_root / "documents" / "page_manifest.csv", index=False)

    # 4. Build DataFrames & Save CSVs
    internal_cols = {"_pay_status", "_pay_interval", "_dest_account", "_reg_account", "_template"}
    clean_inv_rows = [{k: v for k, v in r.items() if k not in internal_cols} for r in invoice_rows]
    invoices_df = pd.DataFrame(clean_inv_rows)
    line_items_df = pd.DataFrame(line_item_rows)

    feat_dict_df = build_feature_dictionary()
    permitted_cols = feat_dict_df[feat_dict_df["permitted_for_training"]]["feature_name"].tolist()
    train_df = invoices_df[permitted_cols].copy()

    gt_cols = [
        "invoice_id", "document_id", "is_fraud", "fraud_type", "fraud_severity",
        "manipulated_fields", "original_invoice_id", "fraud_scenario_id", "expected_decision",
    ]
    gt_df = invoices_df[gt_cols].copy()

    vendors_df.to_csv(data_dir / "Vendors.csv", index=False)
    pos_df.to_csv(data_dir / "Purchase_Orders.csv", index=False)
    invoices_df.to_csv(data_dir / "Invoices.csv", index=False)
    line_items_df.to_csv(data_dir / "Invoice_Line_Items.csv", index=False)
    payments_df.to_csv(data_dir / "Payments.csv", index=False)
    train_df.to_csv(data_dir / "Model_Training_Data.csv", index=False)
    gt_df.to_csv(data_dir / "Ground_Truth.csv", index=False)
    feat_dict_df.to_csv(data_dir / "feature_dictionary.csv", index=False)

    with open(gt_dir / "invoice_annotations.json", "w", encoding="utf-8") as f:
        json.dump(gt_annotations, f, indent=2)

    # 5. Validation & Statistics Reports
    quality_report = run_validation_checks(
        vendors_df, pos_df, invoices_df, line_items_df, payments_df,
        train_df, gt_annotations, expected_counts, pdf_dir, args.generate_pdfs,
    )

    fraud_dist_df = (
        invoices_df["fraud_type"]
        .value_counts()
        .rename_axis("fraud_type")
        .reset_index(name="count")
    )
    fraud_dist_df["percentage"] = (fraud_dist_df["count"] / len(invoices_df) * 100).round(2)
    fraud_dist_df.to_csv(rep_dir / "fraud_distribution.csv", index=False)

    summary = {
        "configuration": {
            "dataset_version": args.dataset_version,
            "all_pages": all_pages,
            "num_invoices": args.num_invoices,
            "num_vendors": args.num_vendors,
            "fraud_rate": args.fraud_rate,
            "seed": args.seed,
            "generate_pdfs": args.generate_pdfs,
            "generate_images": args.generate_images,
        },
        "counts": {
            "invoices": int(len(invoices_df)),
            "legitimate_invoices": int((invoices_df["is_fraud"] == 0).sum()),
            "fraudulent_invoices": int((invoices_df["is_fraud"] == 1).sum()),
            "vendors": int(len(vendors_df)),
            "purchase_orders": int(len(pos_df)),
            "line_items": int(len(line_items_df)),
            "payments": int(len(payments_df)),
        },
        "currency_distribution": invoices_df["currency"].value_counts().to_dict(),
        "fraud_severity_distribution": invoices_df["fraud_severity"].value_counts().to_dict(),
        "invoice_amount_stats": {
            "min": float(invoices_df["total_amount"].min()),
            "median": float(invoices_df["total_amount"].median()),
            "mean": round2(float(invoices_df["total_amount"].mean())),
            "max": float(invoices_df["total_amount"].max()),
        },
        "missing_values": {col: int(cnt) for col, cnt in invoices_df.isna().sum().items() if cnt > 0},
        "document_template_distribution": dict(template_counts),
        "elapsed_seconds": round2(time.time() - t0),
    }

    with open(rep_dir / "dataset_summary.json", "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    with open(rep_dir / "data_quality_report.json", "w", encoding="utf-8") as f:
        json.dump(quality_report, f, indent=2)

    report_lines = [
        "=== AegisPay Synthetic Dataset Generation Report ===",
        f"Total Invoices       : {summary['counts']['invoices']}",
        f"Legitimate / Fraud   : {summary['counts']['legitimate_invoices']} / {summary['counts']['fraudulent_invoices']}",
        f"Vendors / POs        : {summary['counts']['vendors']} / {summary['counts']['purchase_orders']}",
        f"Line Items / Payments: {summary['counts']['line_items']} / {summary['counts']['payments']}",
        f"Currencies           : {summary['currency_distribution']}",
        f"All Validation Passed: {quality_report['all_passed']}",
        f"Sample PDFs Verified : {quality_report['sample_pdfs_verified']} (mismatches={quality_report['sample_pdf_mismatches']})",
        f"Zero Data Leakage    : {quality_report['zero_data_leakage_in_training_set']}",
        f"Elapsed Time         : {summary['elapsed_seconds']}s",
    ]
    report_text = "\n".join(report_lines) + "\n"
    (rep_dir / "generation_report.txt").write_text(report_text, encoding="utf-8")
    print("\n" + report_text)

    if not quality_report["all_passed"]:
        print("WARNING: One or more validation checks failed! See data_quality_report.json", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
