"""Master data of the synthetic enterprise: global item catalog, global customers, per-ERP assortments with
their own numbering, orgs, standard costs and the stock points the simulation keeps stocked.

Everything is drawn from the single seeded generator passed in (``numpy.random.default_rng(SEED)``) in a fixed
order, so the master data is identical on every run and platform. Money is integer micro-units of the org's
local currency (``cost_micro``) as the ERP stores it (JDE 4 implied decimals, SAP price per ``PEINH`` units).
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from . import constants as C

# (family, franchise, category, kind, uom, lot_controlled, shelf_life_years (lo, hi) | None,
#  usd cost lo, hi, global count, jde glpt, jde stkt, oracle item_type, sap mtart, code)
FAMILIES = [
    ("Femoral component", "Knee", "FG", "implant", "EA", True, (3, 5), 650, 3400, 26, "FG01", "M", "FG", "FERT", "KFC"),
    ("Tibial tray", "Knee", "FG", "implant", "EA", True, (3, 5), 500, 2600, 22, "FG01", "M", "FG", "FERT", "KTT"),
    ("Tibial insert", "Knee", "FG", "implant", "EA", True, (3, 5), 250, 1200, 22, "FG01", "M", "FG", "FERT", "KTI"),
    ("Patella", "Knee", "FG", "implant", "EA", True, (3, 5), 150, 600, 10, "FG01", "M", "FG", "FERT", "KPA"),
    ("Hip stem", "Hip", "FG", "implant", "EA", True, (3, 5), 700, 4500, 26, "FG01", "M", "FG", "FERT", "HST"),
    ("Acetabular cup", "Hip", "FG", "implant", "EA", True, (3, 5), 600, 3000, 18, "FG01", "M", "FG", "FERT", "HAC"),
    ("Femoral head", "Hip", "FG", "implant", "EA", True, (3, 5), 300, 1800, 14, "FG01", "M", "FG", "FERT", "HFH"),
    ("Acetabular liner", "Hip", "FG", "implant", "EA", True, (3, 5), 250, 1100, 12, "FG01", "M", "FG", "FERT", "HAL"),
    ("Humeral stem", "Extremities", "FG", "implant", "EA", True, (3, 5), 900, 4200, 12, "FG01", "M", "FG", "FERT", "XHS"),
    ("Glenoid component", "Extremities", "FG", "implant", "EA", True, (3, 5), 500, 2400, 10, "FG01", "M", "FG", "FERT", "XGL"),
    ("Total ankle component", "Extremities", "FG", "implant", "EA", True, (3, 5), 1200, 4500, 8, "FG01", "M", "FG", "FERT", "XTA"),
    ("Locking bone plate", "Trauma", "FG", "implant", "EA", True, (4, 5), 200, 1500, 18, "FG01", "M", "FG", "FERT", "TBP"),
    ("Cortical bone screw", "Trauma", "FG", "implant", "EA", True, (4, 5), 150, 400, 14, "FG01", "M", "FG", "FERT", "TBS"),
    ("Intramedullary nail", "Trauma", "FG", "implant", "EA", True, (4, 5), 600, 1800, 10, "FG01", "M", "FG", "FERT", "TIM"),
    ("Pedicle screw", "Spine", "FG", "implant", "EA", True, (4, 5), 150, 900, 14, "FG01", "M", "FG", "FERT", "SPS"),
    ("Interbody cage", "Spine", "FG", "implant", "EA", True, (3, 5), 600, 2500, 12, "FG01", "M", "FG", "FERT", "SIC"),
    ("Spinal rod", "Spine", "FG", "implant", "EA", True, (4, 5), 150, 700, 8, "FG01", "M", "FG", "FERT", "SRD"),
    ("Knee procedure kit", "Knee", "FG", "kit", "EA", True, (2, 3), 300, 1500, 6, "FG01", "K", "K", "FERT", "KPK"),
    ("Hip procedure kit", "Hip", "FG", "kit", "EA", True, (2, 3), 300, 1400, 6, "FG01", "K", "K", "FERT", "HPK"),
    ("Trauma procedure kit", "Trauma", "FG", "kit", "EA", True, (2, 3), 200, 900, 4, "FG01", "K", "K", "FERT", "TPK"),
    ("Femoral reamer", "Instruments", "FG", "instrument", "EA", False, None, 120, 900, 12, "FG02", "P", "FG", "HAWA", "IRM"),
    ("Broach", "Instruments", "FG", "instrument", "EA", False, None, 150, 850, 10, "FG02", "P", "FG", "HAWA", "IBR"),
    ("Trial component", "Instruments", "FG", "instrument", "EA", False, None, 40, 300, 12, "FG02", "P", "FG", "HAWA", "ITR"),
    ("Impactor", "Instruments", "FG", "instrument", "EA", False, None, 80, 450, 8, "FG02", "P", "FG", "HAWA", "IIM"),
    ("Ti-6Al-4V bar", "Raw materials", "RM", "metal", "KG", True, None, 45, 120, 22, "RM01", "P", "P", "ROH", "RTI"),
    ("CoCr bar", "Raw materials", "RM", "metal", "KG", True, None, 40, 110, 18, "RM01", "P", "P", "ROH", "RCC"),
    ("316L stainless bar", "Raw materials", "RM", "metal", "KG", True, None, 8, 30, 14, "RM01", "P", "P", "ROH", "RSS"),
    ("UHMWPE resin", "Raw materials", "RM", "polymer", "KG", True, (2, 3), 20, 60, 12, "RM01", "P", "P", "ROH", "RPE"),
    ("PEEK rod", "Raw materials", "RM", "polymer", "M", True, (3, 4), 60, 120, 10, "RM01", "P", "P", "ROH", "RPK"),
    ("Thermoformed tray", "Packaging", "RM", "packaging", "EA", False, None, 2, 8, 20, "PK01", "P", "P", "VERP", "PTF"),
    ("Tyvek pouch", "Packaging", "RM", "packaging", "EA", False, None, 2, 5, 18, "PK01", "P", "P", "VERP", "PTY"),
    ("Label stock", "Packaging", "RM", "packaging", "EA", False, None, 2, 3, 16, "PK01", "P", "P", "VERP", "PLB"),
    ("Unfinished femoral forging", "Knee", "WIP", "wip", "EA", False, None, 150, 1500, 18, "WP01", "M", "SA", "HALB", "WFF"),
    ("Unsterilized hip stem", "Hip", "WIP", "wip", "EA", False, None, 200, 1200, 18, "WP01", "M", "SA", "HALB", "WHS"),
    ("Machined tibial tray blank", "Knee", "WIP", "wip", "EA", False, None, 100, 800, 14, "WP01", "M", "SA", "HALB", "WTB"),
    ("Uncoated acetabular shell", "Hip", "WIP", "wip", "EA", False, None, 120, 900, 12, "WP01", "M", "SA", "HALB", "WAS"),
    ("Plate blank", "Trauma", "WIP", "wip", "EA", False, None, 30, 300, 10, "WP01", "M", "SA", "HALB", "WPB"),
    ("Cage blank", "Spine", "WIP", "wip", "EA", False, None, 60, 500, 6, "WP01", "M", "SA", "HALB", "WCB"),
]
FRANCHISE_CODE = {"Knee": "KNE", "Hip": "HIP", "Extremities": "EXT", "Trauma": "TRA", "Spine": "SPN",
                  "Instruments": "INS", "Raw materials": "RMT", "Packaging": "PKG"}

VARIANTS = {
    "implant": ["cementless", "cemented", "porous coated", "HA coated", "standard", "revision", "high offset",
                "posterior stabilized", "cruciate retaining", "modular"],
    "kit": ["primary", "revision", "single use"],
    "instrument": ["standard", "modular", "offset", "curved"],
    "metal": ["dia 25 mm", "dia 40 mm", "dia 60 mm", "dia 80 mm", "plate stock"],
    "polymer": ["medical grade", "GUR 1020", "GUR 1050", "dia 12 mm", "dia 20 mm"],
    "packaging": ["small", "medium", "large", "double barrier"],
    "wip": ["op 10", "op 20", "op 30", "pre-passivation", "pre-coating"],
}

# Fictional place syllables (no real hospital names are composed from these on purpose).
PLACE_A = ["Ael", "Bran", "Cal", "Dorn", "Elv", "Fen", "Gal", "Hal", "Iver", "Jor", "Kel", "Lun", "Mar", "Nor",
           "Orr", "Pell", "Quin", "Ros", "Sel", "Tam", "Ulv", "Var", "Wen", "Yar", "Zel", "Abr", "Bel", "Cor"]
PLACE_B = ["mere", "holt", "wyn", "stead", "brae", "cairn", "dell", "garth", "hollow", "lea", "mark", "rath",
           "shaw", "thorne", "vale", "wick", "by", "ness", "combe", "ley"]
HOSPITAL_SUFFIX = ["Regional Medical Center", "General Hospital", "University Hospital", "Health System",
                   "Memorial Hospital", "Orthopaedic Hospital", "Community Hospital", "Medical Center"]
ASC_SUFFIX = ["Surgery Center", "Orthopaedic Surgery Center", "Ambulatory Surgical Center"]
DIST_SUFFIX = ["Medical Distribution", "Surgical Supply"]


@dataclass
class Master:
    items: pd.DataFrame            # global catalog
    customers: pd.DataFrame        # global customers
    src_items: pd.DataFrame        # one row per (source, item) with the source's own numbers/attributes
    src_customers: pd.DataFrame    # one row per (source, customer) with the source's own ids
    orgs: pd.DataFrame             # internal orgs (+ JDE consignment branches as orgs)
    costs: pd.DataFrame            # (source, org, item_pos) → cost_micro local (+ encoding detail)
    jde_level1: pd.DataFrame       # (source, item_pos) → level-1 cost (consignment valuation)
    stock_points: pd.DataFrame     # what the simulation keeps stocked
    oracle_subinv: pd.DataFrame    # Oracle subinventories (incl. consignment)
    extra: dict = field(default_factory=dict)


def _log_uniform(rng, lo, hi, n):
    return np.exp(rng.uniform(np.log(lo), np.log(hi), n))


def build_items(rng) -> pd.DataFrame:
    rows = []
    gid = 10001
    for (fam, fr, cat, kind, uom, lot, shelf, clo, chi, n, glpt, stkt, otype, mtart, code) in FAMILIES:
        costs = _log_uniform(rng, clo, chi, n)
        sizes = rng.integers(1, 10, n)
        var_idx = rng.integers(0, len(VARIANTS[kind]), n)
        for i in range(n):
            variant = VARIANTS[kind][int(var_idx[i])]
            desc = f"{fam}, {variant}" + (f", size {int(sizes[i])}" if kind in ("implant", "instrument", "wip") else "")
            rows.append({
                "global_item_id": f"GI-{gid}", "catalog_number": f"{code}-{gid % 10000:04d}", "family": fam,
                "franchise": fr, "category": cat, "kind": kind, "uom": uom, "lot_controlled": lot,
                "shelf_lo": shelf[0] if shelf else 0, "shelf_hi": shelf[1] if shelf else 0,
                "cost_usd": round(float(costs[i]), 2), "description": desc, "jde_glpt": glpt, "jde_stkt": stkt,
                "ora_item_type": otype, "sap_mtart": mtart,
            })
            gid += 1
    df = pd.DataFrame(rows)
    # SAP custom material type ZIMP (imported implants) for ~15 % of implants (story S9).
    implants = df.index[df["kind"] == "implant"].to_numpy()
    zimp = rng.choice(implants, size=max(1, int(round(0.15 * len(implants)))), replace=False)
    df.loc[np.sort(zimp), "sap_mtart"] = "ZIMP"
    return df


def _place_names(rng, n) -> list[str]:
    combos = [a + b for a in PLACE_A for b in PLACE_B]
    order = rng.permutation(len(combos))
    return [combos[i] for i in order[:n]]


def build_customers(rng) -> pd.DataFrame:
    """Global customers by country; the per-source lists draw from these (≈15 % appear in ≥ 2 ERPs)."""
    countries = {"US": 175, "CA": 15, "AU": 22, "JP": 26, "SG": 7, "CN": 9, "FR": 17, "NL": 10, "GB": 20,
                 "IE": 16, "DE": 26, "CH": 10, "BR": 13}
    total = sum(countries.values())
    places = _place_names(rng, total + 10)
    rows = []
    k = 1
    p = 0
    for country in sorted(countries):
        for _ in range(countries[country]):
            u = rng.random()
            place = places[p]
            p += 1
            if u < 0.75:
                ctype, suffix = "HOSPITAL", HOSPITAL_SUFFIX[int(rng.integers(0, len(HOSPITAL_SUFFIX)))]
            elif u < 0.95:
                ctype, suffix = "ASC", ASC_SUFFIX[int(rng.integers(0, len(ASC_SUFFIX)))]
            else:
                ctype, suffix = "DISTRIBUTOR", DIST_SUFFIX[int(rng.integers(0, len(DIST_SUFFIX)))]
            k += 1
            rows.append({"global_customer_id": f"GC-{k:05d}", "name": f"{place} {suffix}", "city": place,
                         "country": country, "customer_type": ctype})
    df = pd.DataFrame(rows)
    gc1 = pd.DataFrame([{"global_customer_id": C.S8_GLOBAL_CUSTOMER[0], "name": C.S8_GLOBAL_CUSTOMER[1],
                         "city": "Northlake", "country": "US", "customer_type": "HOSPITAL"}])
    return pd.concat([gc1, df], ignore_index=True)


def assign_source_items(rng, items: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for si, src in enumerate(C.SOURCES):
        n = C.VOLUMES[src][0]
        want = {"FG": int(round(n * 0.60)), "RM": int(round(n * 0.25))}
        want["WIP"] = n - want["FG"] - want["RM"]
        picked = []
        for cat in C.CATEGORIES:
            pool = items.index[items["category"] == cat].to_numpy()
            if src == "ORA_INTL" and cat == "FG":   # S2 needs the hip stem family in ORA_INTL
                stems = items.index[items["family"] == "Hip stem"].to_numpy()
                forced = stems[:10]
                rest = np.setdiff1d(pool, forced)
                extra = rng.choice(rest, size=want[cat] - len(forced), replace=False)
                picked.extend(np.sort(np.concatenate([forced, extra])).tolist())
            else:
                picked.extend(np.sort(rng.choice(pool, size=want[cat], replace=False)).tolist())
        for k, gi in enumerate(picked):
            it = items.loc[gi]
            if src.startswith("JDE") or C.PLATFORM[src] == "JDE_E1":
                base = {"JDE_APAC": 210001, "JDE_AMER": 50001, "JDE_EMEA": 70001}[src]
                native = base + 3 * k
                item_id = str(native)
                number = it["catalog_number"]
            elif C.PLATFORM[src] == "ORACLE_EBS":
                base = {"ORA_INTL": 2400000, "ORA_AMER": 8800000}[src]
                native = base + 11 * k
                item_id = str(native)
                number = it["catalog_number"]
            else:
                if it["sap_mtart"] == "ZIMP":
                    native = 0
                    item_id = "ZI-" + it["catalog_number"]
                else:
                    native = 100000000 + 17 * k
                    item_id = str(native)
                number = item_id
            rows.append({"source": src, "item_pos": k, "gidx": int(gi), "native_id": int(native),
                         "source_item_id": item_id, "item_number": number})
    df = pd.DataFrame(rows)
    df = df.merge(items, left_on="gidx", right_index=True, how="left")
    # SAP: price unit for low-value RM (T7) and moving-average valuation for some RM
    df["peinh"] = 1
    df.loc[(df["source"] == "SAP_S4") & (df["kind"] == "packaging"), "peinh"] = 100
    df.loc[(df["source"] == "SAP_S4") & (df["family"] == "316L stainless bar"), "peinh"] = 10
    df["vprsv"] = "S"
    sap_rm = df.index[(df["source"] == "SAP_S4") & (df["category"] == "RM")].to_numpy()
    mov = rng.choice(sap_rm, size=int(round(0.2 * len(sap_rm))), replace=False)
    df.loc[np.sort(mov), "vprsv"] = "V"
    # SAP batch management (MARC.XCHPF): lot-controlled materials are batch managed (~60 % of materials, T5)
    df["batch_managed"] = df["lot_controlled"]
    return df.reset_index(drop=True)


def assign_source_customers(rng, customers: pd.DataFrame) -> pd.DataFrame:
    rows = []
    used: dict[str, int] = {}   # global id → number of sources it appears in
    for src in C.SOURCES:
        n = C.VOLUMES[src][1]
        countries = list(C.CUSTOMER_COUNTRIES[src])
        weights = np.array(C.COUNTRY_WEIGHTS[src], dtype=float)
        counts = np.floor(weights * n).astype(int)
        counts[0] += n - counts.sum()
        chosen: list[int] = []
        if src in C.S8_SOURCES:
            chosen.append(0)            # GC-00001 Northlake Health System (US)
            counts[countries.index("US")] -= 1
        for ci, country in enumerate(countries):
            pool = customers.index[(customers["country"] == country) & (customers.index != 0)].to_numpy()
            fresh = np.array([g for g in pool if customers.at[g, "global_customer_id"] not in used], dtype=int)
            reused = np.array([g for g in pool if customers.at[g, "global_customer_id"] in used], dtype=int)
            need = int(counts[ci])
            n_reuse = min(len(reused), int(round(need * 0.26)))
            n_fresh = min(len(fresh), need - n_reuse)
            n_reuse = need - n_fresh
            pick = []
            if n_fresh:
                pick.extend(rng.choice(fresh, size=n_fresh, replace=False).tolist())
            if n_reuse:
                pick.extend(rng.choice(reused, size=min(n_reuse, len(reused)), replace=False).tolist())
            chosen.extend(sorted(int(x) for x in pick))
        for g in chosen:
            gid = customers.at[g, "global_customer_id"]
            used[gid] = used.get(gid, 0) + 1
        for k, g in enumerate(chosen):
            c = customers.loc[g]
            rec = {"source": src, "cust_pos": k, "gidx": int(g), "global_customer_id": c["global_customer_id"],
                   "global_customer_name": c["name"], "name": c["name"], "city": c["city"], "country": c["country"],
                   "customer_type": c["customer_type"]}
            if C.PLATFORM[src] == "JDE_E1":
                base = {"JDE_APAC": 4100001, "JDE_AMER": 2100001, "JDE_EMEA": 3100001}[src]
                an8 = base + 3 * k
                rec.update(native_id=an8, source_customer_id=str(an8), account_id=0, party_id=0)
            elif C.PLATFORM[src] == "ORACLE_EBS":
                base = {"ORA_INTL": 5000100, "ORA_AMER": 8000100}[src]
                acct = base + 7 * k
                rec.update(native_id=acct, source_customer_id=str(acct),
                           account_id={"ORA_INTL": 70001, "ORA_AMER": 71001}[src] + k,
                           party_id={"ORA_INTL": 90001, "ORA_AMER": 93001}[src] + k)
            else:
                kunnr = 100000 + 5 * k
                rec.update(native_id=kunnr, source_customer_id=str(kunnr), account_id=0, party_id=0)
            rows.append(rec)
    df = pd.DataFrame(rows)
    # Each ERP spells its customer names its own way (the governed global name stays on the xref).
    jde = df["source"].isin(["JDE_APAC", "JDE_AMER", "JDE_EMEA"])
    df.loc[jde, "name"] = df.loc[jde, "name"].str.upper()
    sap = df["source"] == "SAP_S4"
    df.loc[sap, "name"] = df.loc[sap, "name"].str.slice(0, 35)
    return df


def build_orgs(src_customers: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for src in C.SOURCES:
        for (code, name, otype, cur, country, city) in C.ORGS[src]:
            rows.append({"source": src, "org": code, "org_name": name, "org_type": otype, "currency": cur,
                         "country": country, "city": city, "cust_pos": -1})
    # JDE consignment branch/plants: one per customer, owned by the instance's distribution company.
    for src in ("JDE_APAC", "JDE_AMER", "JDE_EMEA"):
        owner = C.JDE_CONSIGNMENT_COMPANY_ORG[src]
        cur = C.JDE_COMPANY[src][owner][2]
        cs = src_customers[src_customers["source"] == src]
        for _, c in cs.iterrows():
            code = f"CSG{int(c['cust_pos']) + 1:04d}"
            rows.append({"source": src, "org": code, "org_name": f"Consignment {c['name']}"[:30],
                         "org_type": "CONSIGNMENT", "currency": cur, "country": c["country"], "city": c["city"],
                         "cust_pos": int(c["cust_pos"])})
    return pd.DataFrame(rows)


def org_currency(orgs: pd.DataFrame) -> dict[tuple[str, str], str]:
    return {(r.source, r.org): r.currency for r in orgs.itertuples()}


def consignment_org(src: str, country: str, cust_pos: int) -> str:
    """Org that holds a customer's consigned stock (JDE: its own consignment branch)."""
    if C.PLATFORM[src] == "JDE_E1":
        return f"CSG{cust_pos + 1:04d}"
    return C.CUSTOMER_COUNTRIES[src][country]


def build_costs(rng, src_items: pd.DataFrame, orgs: pd.DataFrame):
    """Standard cost per (source, internal org, item) in the org's currency, encoded the way the ERP stores it."""
    rows = []
    lvl1 = []
    internal = orgs[orgs["org_type"] != "CONSIGNMENT"]
    for src in C.SOURCES:
        its = src_items[src_items["source"] == src]
        org_rows = internal[internal["source"] == src]
        for org in org_rows.itertuples():
            fx = C.BASE_FX[org.currency]
            var = rng.uniform(0.96, 1.04, len(its))
            local = its["cost_usd"].to_numpy() * var / fx
            for (it, loc_cost) in zip(its.itertuples(), local):
                rows.append(_encode_cost(src, org.org, it, float(loc_cost), rng))
        if C.PLATFORM[src] == "JDE_E1":
            cur = C.JDE_COMPANY[src][C.JDE_CONSIGNMENT_COMPANY_ORG[src]][2]
            for it in its.itertuples():
                councs = int(round(it.cost_usd / C.BASE_FX[cur] * 10000))
                lvl1.append({"source": src, "item_pos": it.item_pos, "councs": councs, "cost_micro": councs * 100})
    return pd.DataFrame(rows), pd.DataFrame(lvl1)


def _encode_cost(src: str, org: str, it, loc_cost: float, rng) -> dict:
    rec = {"source": src, "org": org, "item_pos": it.item_pos}
    plat = C.PLATFORM[src]
    if plat == "JDE_E1":
        councs = max(1, int(round(loc_cost * 10000)))
        rec.update(cost_micro=councs * 100, councs=councs, item_cost_e6=0, stprs_c=0, verpr_c=0, peinh=1, vprsv="")
    elif plat == "ORACLE_EBS":
        e5 = max(1, int(round(loc_cost * 100000)))
        rec.update(cost_micro=e5 * 10, councs=0, item_cost_e6=e5 * 10, stprs_c=0, verpr_c=0, peinh=1, vprsv="")
    else:
        peinh = int(it.peinh)
        cents = max(1, int(round(loc_cost * peinh * 100)))
        other = max(1, int(round(cents * float(rng.uniform(0.9, 1.1)))))
        if it.vprsv == "S":
            stprs_c, verpr_c = cents, other
        else:
            stprs_c, verpr_c = other, cents
        rec.update(cost_micro=cents * 10000 // peinh, councs=0, item_cost_e6=0, stprs_c=stprs_c, verpr_c=verpr_c,
                   peinh=peinh, vprsv=it.vprsv)
    return rec


def build_oracle_subinv(src_customers: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for src in ("ORA_INTL", "ORA_AMER"):
        for (code, _name, otype, _cur, _country, _city) in C.ORGS[src]:
            base = [("STORES", "Main stores", 1, "Active", "STORES"),
                    ("FGI", "Finished goods inventory", 1, "Active", "STORES"),
                    ("MRB", "Material review board", 2, "Quarantine", "MRB"),
                    ("RTN", "Customer returns", 2, "Active", "RETURNS"),
                    ("INSP", "Receiving inspection", 2, "Inspection", "STORES")]
            for (name, desc, avail, status, attr2) in base:
                rows.append({"source": src, "org": code, "subinv": name, "description": desc, "availability": avail,
                             "status_code": status, "attribute1": None, "attribute2": attr2, "cust_pos": -1})
        cs = src_customers[src_customers["source"] == src]
        for c in cs.itertuples():
            rows.append({"source": src, "org": C.CUSTOMER_COUNTRIES[src][c.country],
                         "subinv": f"CSG{c.cust_pos + 1:05d}", "description": f"Consignment {c.name}"[:50],
                         "availability": 1, "status_code": "Active", "attribute1": c.source_customer_id,
                         "attribute2": "CONSIGNMENT", "cust_pos": int(c.cust_pos)})
        if src == "ORA_AMER":   # S7: consignment subinventories whose DFF customer was never filled in
            for name in C.S7_UNRESOLVED_SUBINV:
                rows.append({"source": src, "org": "ODC", "subinv": name, "description": "Consignment field bank",
                             "availability": 1, "status_code": "Active", "attribute1": None,
                             "attribute2": "CONSIGNMENT", "cust_pos": -2})
    return pd.DataFrame(rows)


def build_stock_points(rng, src_items: pd.DataFrame, src_customers: pd.DataFrame, orgs: pd.DataFrame) -> pd.DataFrame:
    """Internal (org × item, ~70 % of items per org) and consignment (customer × 12–35 FG lot items) stock points."""
    rows = []
    internal = orgs[orgs["org_type"] != "CONSIGNMENT"]
    for src in C.SOURCES:
        its = src_items[src_items["source"] == src].reset_index(drop=True)
        for org in internal[internal["source"] == src].itertuples():
            held = rng.random(len(its)) < 0.70
            n_lots = rng.integers(1, 4, len(its))
            u = rng.random(len(its))
            for it, h, nl, uu in zip(its.itertuples(), held, n_lots, u):
                if not h:
                    continue
                lot_qty = _internal_lot_qty(it, float(uu))
                rows.append({"source": src, "org": org.org, "holding": "I", "cust_pos": -1, "item_pos": it.item_pos,
                             "target_lots": int(nl) if it.lot_controlled else 1, "lot_qty": lot_qty,
                             "par": 0, "usage_p": 0.0})
        cs = src_customers[src_customers["source"] == src]
        fg_lot = its[(its["category"] == "FG") & (its["lot_controlled"])]
        for c in cs.itertuples():
            n_items = int(rng.integers(12, 36))
            pick = np.sort(rng.choice(fg_lot["item_pos"].to_numpy(), size=min(n_items, len(fg_lot)), replace=False))
            pars = rng.integers(2, 13, len(pick))
            n_lots = rng.integers(1, 4, len(pick))
            usage = rng.uniform(0.02, 0.10, len(pick))
            org = consignment_org(src, c.country, int(c.cust_pos))
            for ip, par, nl, us in zip(pick, pars, n_lots, usage):
                rows.append({"source": src, "org": org, "holding": "C", "cust_pos": int(c.cust_pos),
                             "item_pos": int(ip), "target_lots": int(min(nl, par)), "lot_qty": 0, "par": int(par),
                             "usage_p": float(us)})
        if src == "ORA_AMER":   # S7: two unresolved consignment banks
            for k, name in enumerate(C.S7_UNRESOLVED_SUBINV):
                pick = np.sort(rng.choice(fg_lot["item_pos"].to_numpy(), size=8, replace=False))
                for ip in pick:
                    rows.append({"source": src, "org": "ODC", "holding": "C", "cust_pos": -2 - k,
                                 "item_pos": int(ip), "target_lots": 1, "lot_qty": 0, "par": int(rng.integers(2, 7)),
                                 "usage_p": 0.03})
    df = pd.DataFrame(rows)
    df.insert(0, "sp", np.arange(len(df), dtype=np.int64))
    return df


def _internal_lot_qty(it, u: float) -> int:
    """Lot size in milli-units. Expensive implants are stocked in small lots, bar stock in kilos."""
    cat, kind, cost = it.category, it.kind, float(it.cost_usd)
    if cat == "FG":
        if kind == "instrument":
            lo, hi = 20, 160
        elif kind == "kit":
            lo, hi = 20, 160
        else:
            hi = max(24.0, min(600.0, 70000.0 / cost))
            lo = max(20.0, hi / 6)
        q = lo + (hi - lo) * u ** 1.4
        return int(round(q)) * 1000
    if cat == "RM":
        if kind == "packaging":
            q = 500 + 4500 * u ** 1.4
            return int(round(q)) * 1000
        q = 60 + 1500 * u ** 1.6
        return int(round(q * 1000))
    q = 20 + 280 * u ** 1.4
    return int(round(q)) * 1000


def build(rng) -> Master:
    items = build_items(rng)
    customers = build_customers(rng)
    src_items = assign_source_items(rng, items)
    src_customers = assign_source_customers(rng, customers)
    orgs = build_orgs(src_customers)
    costs, lvl1 = build_costs(rng, src_items, orgs)
    subinv = build_oracle_subinv(src_customers)
    sps = build_stock_points(rng, src_items, src_customers, orgs)
    return Master(items=items, customers=customers, src_items=src_items, src_customers=src_customers, orgs=orgs,
                  costs=costs, jde_level1=lvl1, stock_points=sps, oracle_subinv=subinv)
