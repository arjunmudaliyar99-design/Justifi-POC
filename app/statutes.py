"""Law-as-of-date table: which sections were replaced, by what, and from when.

Each entry is keyed by (act, section) in normalised form. `confirm=True` marks
mappings to re-check against India Code before showing a client.
"""
from datetime import date

NEW_CRIMINAL_LAWS = date(2024, 7, 1)  # BNS, BNSS, BSA in force

# (old_act, old_section) -> details
REPLACED = {
    ("IPC", "420"): {"new": "BNS s.318(4)", "from": NEW_CRIMINAL_LAWS, "topic": "Cheating"},
    ("IPC", "406"): {"new": "BNS s.316(2)", "from": NEW_CRIMINAL_LAWS, "topic": "Criminal breach of trust"},
    ("IPC", "498A"): {"new": "BNS s.85 (cruelty), s.86 (definition)", "from": NEW_CRIMINAL_LAWS, "topic": "Cruelty by husband or relatives"},
    ("IPC", "302"): {"new": "BNS s.103", "from": NEW_CRIMINAL_LAWS, "topic": "Murder"},
    ("IPC", "304B"): {"new": "BNS s.80", "from": NEW_CRIMINAL_LAWS, "topic": "Dowry death"},
    ("IPC", "120B"): {"new": "BNS s.61(2)", "from": NEW_CRIMINAL_LAWS, "topic": "Criminal conspiracy"},
    ("CRPC", "438"): {"new": "BNSS s.482", "from": NEW_CRIMINAL_LAWS, "topic": "Anticipatory bail"},
    ("CRPC", "482"): {"new": "BNSS s.528", "from": NEW_CRIMINAL_LAWS, "topic": "Inherent powers of High Court"},
    ("CRPC", "41A"): {"new": "BNSS s.35(3)", "from": NEW_CRIMINAL_LAWS, "topic": "Notice of appearance before arrest"},
    ("CRPC", "156(3)"): {"new": "BNSS s.175(3)", "from": NEW_CRIMINAL_LAWS, "topic": "Magistrate-ordered investigation"},
    ("CRPC", "125"): {"new": "BNSS s.144", "from": NEW_CRIMINAL_LAWS, "topic": "Maintenance"},
    ("EVIDENCE ACT", "65B"): {"new": "BSA s.63", "from": NEW_CRIMINAL_LAWS, "topic": "Electronic records"},
    ("MV ACT", "149"): {"new": "MV Act s.150 (as substituted by the 2019 Amendment)", "from": date(2022, 4, 1),
                        "topic": "Insurer's duty to satisfy awards and defences", "confirm": True},
}

# Laws whose provisions are not yet (fully) in force.
COMMENCEMENT = {
    "DPDP ACT": {"from": date(2027, 5, 13), "note": "Substantive obligations (ss.5, 6, 8, 11) commence 13 May 2027 per the Rajalingam review; confirm against the eGazette notification.", "confirm": True},
}

PROCEDURAL = {"CRPC", "EVIDENCE ACT"}  # follow the date of the proceeding, not of the offence

ALIASES = {
    "INDIAN PENAL CODE": "IPC", "IPC": "IPC",
    "CRPC": "CRPC", "CR.P.C.": "CRPC", "CR.P.C": "CRPC", "CODE OF CRIMINAL PROCEDURE": "CRPC",
    "EVIDENCE ACT": "EVIDENCE ACT", "INDIAN EVIDENCE ACT": "EVIDENCE ACT",
    "MV ACT": "MV ACT", "MOTOR VEHICLES ACT": "MV ACT", "M.V. ACT": "MV ACT",
    "DPDP ACT": "DPDP ACT", "MOFA": "MOFA", "MAHARASHTRA OWNERSHIP FLATS ACT": "MOFA",
    "NI ACT": "NI ACT", "NEGOTIABLE INSTRUMENTS ACT": "NI ACT", "IBC": "IBC", "INSOLVENCY AND BANKRUPTCY CODE": "IBC", "DPDP": "DPDP ACT", "DIGITAL PERSONAL DATA PROTECTION ACT": "DPDP ACT",
}


def _norm_act(act: str) -> str:
    a = act.upper().replace(",", " ").strip()
    for year in ("1860", "1973", "1872", "1988", "2023", "1963", "1881", "2016", "1997", "2019", "2002", "1996"):
        a = a.replace(year, "")
    a = " ".join(a.split())
    return ALIASES.get(a, a)


def _norm_section(section: str) -> str:
    s = section.upper().replace("SECTION", "").replace("SEC.", "").replace("S.", "").strip()
    return s.replace(" ", "")


def key(act: str, section: str) -> tuple[str, str]:
    return _norm_act(act), _norm_section(section)


def check_statute(act: str, section: str, event_date: date | None, today: date) -> dict:
    """Return a status dict for one statutory reference."""
    a, s = _norm_act(act), _norm_section(section)
    hit = REPLACED.get((a, s))
    if hit:
        if event_date and event_date < hit["from"] and a in PROCEDURAL:
            return {"status": "warning", "label": "Depends on filing date",
                    "detail": f"{act} s.{section} is procedural, so it follows the date of the proceeding, not the offence. "
                              f"Proceedings pending on {hit['from']:%d %b %Y} continue under the old law (BNSS s.531 savings); "
                              f"applications filed after that generally fall under {hit['new']}. Confirm the filing date.",
                    "confirm": True}
        if event_date and event_date < hit["from"]:
            return {"status": "ok", "label": "Correct for these facts",
                    "detail": f"Facts pre-date {hit['from']:%d %b %Y}, so {act} s.{section} still governs. "
                              f"For later events use {hit['new']}.", "confirm": hit.get("confirm", False)}
        if hit["from"] <= today:
            return {"status": "outdated", "label": "Outdated law",
                    "detail": f"{act} s.{section} ({hit['topic']}) was replaced by {hit['new']} "
                              f"from {hit['from']:%d %b %Y}." + ("" if event_date else
                              " If the events happened before that date, the old section may still apply."),
                    "replacement": hit["new"], "confirm": hit.get("confirm", False)}
    comm = COMMENCEMENT.get(a)
    if comm and today < comm["from"]:
        return {"status": "warning", "label": "Not yet in force",
                "detail": comm["note"], "confirm": comm.get("confirm", False)}
    return {"status": "ok", "label": "No change on record",
            "detail": "No amendment in our tracked list. Not a guarantee: the tracked list covers priority acts only.",
            "confirm": False}


def table() -> list[dict]:
    rows = [{"old": f"{a} s.{s}", "new": v["new"], "from": v["from"].isoformat(), "topic": v["topic"],
             "confirm": v.get("confirm", False)} for (a, s), v in REPLACED.items()]
    rows += [{"old": a, "new": "Commencement", "from": v["from"].isoformat(), "topic": v["note"],
              "confirm": v.get("confirm", False)} for a, v in COMMENCEMENT.items()]
    return rows
