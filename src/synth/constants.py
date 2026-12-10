"""Fixed parameters of the synthetic enterprise "Orthova Medical (synthetic)" (contracts/synthetic_spec.md).

Everything here is data the generator is calibrated on. The ERP-specific facts (decimals, org codes, currencies)
mirror contracts/SNAPSHOT_FACT_DESIGN.md §1; tests check they agree with model/warehouse.yml.
"""
from __future__ import annotations

import datetime as dt

SEED = 20261209
SIM_START = dt.date(2026, 9, 11)
HISTORY_END = dt.date(2026, 12, 9)
EPOCH = dt.date(1970, 1, 1)

ENTERPRISE = "Orthova Medical (synthetic)"

SOURCES = ["JDE_APAC", "JDE_AMER", "JDE_EMEA", "ORA_INTL", "ORA_AMER", "SAP_S4"]

PLATFORM = {"JDE_APAC": "JDE_E1", "JDE_AMER": "JDE_E1", "JDE_EMEA": "JDE_E1",
            "ORA_INTL": "ORACLE_EBS", "ORA_AMER": "ORACLE_EBS", "SAP_S4": "SAP_S4"}

SOURCE_INFO = {
    # source: (name, release, region, qty_decimals, cost_decimals, sort_order)
    "JDE_APAC": ("JD Edwards APAC", "9.2", "APAC", 0, 4, 1),
    "ORA_INTL": ("Oracle International", "R12.2", "EMEA", 0, 0, 2),
    "SAP_S4": ("SAP S/4HANA", "2023", "Global", 0, 0, 3),
    "JDE_AMER": ("JD Edwards Americas 9.0", "9.0", "Americas", 0, 4, 4),
    "JDE_EMEA": ("JD Edwards EMEA 9.1", "9.1", "EMEA", 2, 4, 5),
    "ORA_AMER": ("Oracle Americas", "R12.2", "Americas", 0, 0, 6),
}
MAX_CARRY_FORWARD_DAYS = 3

# Internal orgs: (org code, name, org type, currency, country, city)
ORGS = {
    "JDE_APAC": [("AU10", "Orthova Sydney Distribution Centre", "DC", "AUD", "AU", "Sydney"),
                 ("JP10", "Orthova Tokyo Distribution Center", "DC", "JPY", "JP", "Tokyo"),
                 ("SG10", "Orthova Singapore Distribution Centre", "DC", "SGD", "SG", "Singapore"),
                 ("CN10", "Orthova Suzhou Plant", "PLANT", "CNY", "CN", "Suzhou")],
    "JDE_AMER": [("M10", "Orthova Louisville Distribution Center", "DC", "USD", "US", "Louisville"),
               ("M20", "Orthova Columbus Plant", "PLANT", "USD", "US", "Columbus")],
    "JDE_EMEA": [("F10", "Orthova Lyon Plant", "PLANT", "EUR", "FR", "Lyon"),
               ("N10", "Orthova Amsterdam Distribution Center", "DC", "EUR", "NL", "Amsterdam"),
               ("U10", "Orthova Reading Distribution Center", "DC", "GBP", "GB", "Reading")],
    "ORA_INTL": [("IE1", "Orthova Cork Plant", "PLANT", "EUR", "IE", "Cork"),
                 ("DE1", "Orthova Frankfurt Distribution Center", "DC", "EUR", "DE", "Frankfurt"),
                 ("CH1", "Orthova Basel Plant", "PLANT", "CHF", "CH", "Basel"),
                 ("UK1", "Orthova Leeds Distribution Center", "DC", "GBP", "GB", "Leeds")],
    "ORA_AMER": [("OUS", "Orthova Warsaw IN Plant", "PLANT", "USD", "US", "Warsaw"),
                  ("ODC", "Orthova Indianapolis Distribution Center", "DC", "USD", "US", "Indianapolis"),
                  ("OCA", "Orthova Mississauga Distribution Center", "DC", "CAD", "CA", "Mississauga")],
    "SAP_S4": [("1000", "Orthova Atlanta Plant", "PLANT", "USD", "US", "Atlanta"),
               ("2000", "Orthova Tuttlingen Plant", "PLANT", "EUR", "DE", "Tuttlingen"),
               ("3000", "Orthova Osaka Distribution Center", "DC", "JPY", "JP", "Osaka"),
               ("4000", "Orthova Sao Paulo Distribution Center", "DC", "BRL", "BR", "Sao Paulo")],
}

# Volumes per source (synthetic_spec.md "Volumes")
VOLUMES = {  # items, consignment customers, open WIP orders
    "JDE_APAC": (220, 45, 35),
    "JDE_AMER": (260, 70, 45),
    "JDE_EMEA": (160, 35, 20),
    "ORA_INTL": (240, 55, 40),
    "ORA_AMER": (320, 90, 60),
    "SAP_S4": (300, 75, 55),
}

# Countries the source's consignment customers are in → which internal org owns the consigned stock.
CUSTOMER_COUNTRIES = {
    "JDE_APAC": {"AU": None, "JP": None, "SG": None, "CN": None},
    "JDE_AMER": {"US": None},
    "JDE_EMEA": {"FR": None, "NL": None, "GB": None},
    "ORA_INTL": {"IE": "DE1", "DE": "DE1", "CH": "DE1", "GB": "UK1"},
    "ORA_AMER": {"US": "ODC", "CA": "OCA"},
    "SAP_S4": {"US": "1000", "DE": "2000", "JP": "3000", "BR": "4000"},
}
COUNTRY_WEIGHTS = {"JDE_APAC": [0.45, 0.30, 0.10, 0.15], "JDE_AMER": [1.0], "JDE_EMEA": [0.45, 0.25, 0.30],
                   "ORA_INTL": [0.25, 0.40, 0.15, 0.20], "ORA_AMER": [0.85, 0.15],
                   "SAP_S4": [0.40, 0.25, 0.20, 0.15]}

# JDE: consigned (field) stock is owned by the instance's distribution company; branch → company → currency.
JDE_COMPANY = {
    "JDE_APAC": {"AU10": ("00010", "Orthova Medical APAC Pty Ltd", "AUD"),
                 "JP10": ("00020", "Orthova Medical Japan KK", "JPY"),
                 "SG10": ("00030", "Orthova Medical Singapore Pte Ltd", "SGD"),
                 "CN10": ("00040", "Orthova Medical (Suzhou) Co Ltd", "CNY")},
    "JDE_AMER": {"M10": ("00100", "Orthova Americas Inc", "USD"),
               "M20": ("00200", "Orthova Manufacturing LLC", "USD")},
    "JDE_EMEA": {"F10": ("00310", "Orthova France SAS", "EUR"),
               "N10": ("00320", "Orthova Europe BV", "EUR"),
               "U10": ("00330", "Orthova UK Ltd", "GBP")},
}
JDE_CONSIGNMENT_COMPANY_ORG = {"JDE_APAC": "AU10", "JDE_AMER": "M10", "JDE_EMEA": "N10"}

# Oracle ledgers (set_of_books_id) per org
ORA_ORG_IDS = {"ORA_INTL": {"IE1": 201, "DE1": 202, "CH1": 203, "UK1": 204},
               "ORA_AMER": {"OUS": 301, "ODC": 302, "OCA": 303}}
ORA_LEDGERS = {"ORA_INTL": {"IE1": (2101, "Orthova Ireland Ltd", "EUR"), "DE1": (2102, "Orthova Deutschland GmbH", "EUR"),
                            "CH1": (2103, "Orthova Suisse SA", "CHF"), "UK1": (2104, "Orthova UK Ltd", "GBP")},
               "ORA_AMER": {"OUS": (2201, "Orthova US Inc", "USD"), "ODC": (2201, "Orthova US Inc", "USD"),
                             "OCA": (2202, "Orthova Canada Inc", "CAD")}}

# SAP: plant → company code
SAP_COMPANY = {"1000": ("1000", "Orthova Medical Inc", "USD"), "2000": ("2000", "Orthova Medical GmbH", "EUR"),
               "3000": ("3000", "Orthova Medical KK", "JPY"), "4000": ("4000", "Orthova Medica Ltda", "BRL")}

BASE_FX = {"USD": 1.0, "AUD": 0.66, "JPY": 0.0067, "SGD": 0.74, "CNY": 0.14, "EUR": 1.08, "GBP": 1.27,
           "CHF": 1.13, "CAD": 0.73, "BRL": 0.19}
CURRENCIES = sorted(BASE_FX)
FX_DAILY_STEP = 0.003

# Stock statuses in precedence order (== model/warehouse.yml stock_statuses)
STOCK_STATUSES = ["EXPIRED", "BLOCKED", "HOLD", "QUALITY_INSPECTION", "RESTRICTED", "RETURNS", "IN_TRANSIT",
                  "NON_NETTABLE_LOCATION", "AVAILABLE", "WIP_IN_PROCESS"]
HOLDING_TYPES = ["CUSTOMER_CONSIGNMENT", "INTERNAL"]
CATEGORIES = ["FG", "RM", "WIP"]

# Planted stories (contracts/synthetic_spec.md)
S1_MISSING = ("JDE_AMER", dt.date(2026, 11, 21))
MISSING_EXTRACTS = {S1_MISSING}
S2_QUARANTINE_START = dt.date(2026, 11, 25)
S2_RELEASE = dt.date(2026, 12, 4)
S3_EXPIRY = dt.date(2026, 11, 29)        # last valid day; EXPIRED from 2026-11-30 (expiry < snapshot_date)
S3_PULL_MAX_DAYS = 7
S6_NEG_RANGE = (6, 10)
S8_GLOBAL_CUSTOMER = ("GC-00001", "Northlake Health System")
S8_SOURCES = ("ORA_AMER", "JDE_AMER", "SAP_S4")
S7_UNRESOLVED_SUBINV = ("CSG90001", "CSG90002")


def day_num(d: dt.date) -> int:
    return (d - EPOCH).days


def from_day(n: int) -> dt.date:
    return EPOCH + dt.timedelta(days=int(n))


def qty_step_milli(source: str, uom: str) -> int:
    """Quantity granularity in milli-units: EA is whole; KG/M follow what the ERP can store."""
    if uom == "EA":
        return 1000
    if PLATFORM[source] == "JDE_E1":
        return 1000 // (10 ** SOURCE_INFO[source][3]) if SOURCE_INFO[source][3] else 1000
    return 1   # Oracle DECIMAL(18,4) / SAP DECIMAL(13,3): 3 decimals
