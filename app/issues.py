"""Topics followed for new judgments: a starter set with landmark judgments, plus any the user adds.

The Ask page does not depend on these; it takes any question.

Each case: `must` = words that must all appear in the Indian Kanoon title;
`date` = judgment date as Indian Kanoon prints it (pins the final judgment, not interim orders).
A case with date=None is matched on parties only and flagged for checking.
"""

from pathlib import Path

from . import store

CUSTOM = Path(__file__).resolve().parent.parent / "data" / "topics.json"

ISSUES = [
    {"id": 1, "title": "Supply default, FIR (IPC 420/406), quashing and anticipatory bail",
     "topic": "quashing FIR civil dispute cheating criminal breach of trust commercial transaction",
     "cases": [
         {"name": "Siddharam Satlingappa Mhetre v. State of Maharashtra", "must": ["siddharam", "mhetre"], "date": "2 December, 2010"},
         {"name": "Mohammed Ibrahim v. State of Bihar", "must": ["mohammed ibrahim", "bihar"], "date": None},
     ]},
    {"id": 2, "title": "WB Premises Tenancy Act s.7(3): striking out defence",
     "topic": "West Bengal Premises Tenancy Act 1997 section 7(3) strike out defence deposit rent",
     "cases": [  # No SC landmark: relevant Calcutta HC decisions, checked to discuss s.7(3)
         {"name": "Bina Devi Binani v. Ramesh Kumar Gupta (Cal HC)", "must": ["bina devi binani"], "date": "14 May, 2015", "court": "highcourts"},
         {"name": "Santimoyee Roy v. Jayanta Kumar Ghosh (Cal HC)", "must": ["santimoyee roy"], "date": "20 January, 2026", "court": "highcourts"},
     ]},
    {"id": 3, "title": "MOFA s.11: unilateral deemed conveyance, DDR jurisdiction",
     "topic": "MOFA section 11 deemed conveyance competent authority title dispute",
     "cases": [  # No SC landmark: relevant Bombay HC decisions, checked to discuss s.11 deemed conveyance
         {"name": "Kashish Park Realty v. State of Maharashtra (Bom HC)", "must": ["kashish park"], "date": "11 December, 2020", "court": "highcourts"},
         {"name": "Darshan Mandir CHS v. District Deputy Registrar (Bom HC)", "must": ["darshan mandir"], "date": "22 June, 2026", "court": "highcourts"},
         {"name": "Bhupesh Gajanan Sankhe v. State of Maharashtra (Bom HC)", "must": ["bhupesh gajanan sankhe"], "date": "30 April, 2024", "court": "highcourts"},
     ]},
    {"id": 4, "title": "NI Act 138/141: resigned independent director",
     "topic": "section 141 Negotiable Instruments Act independent director resigned quashing",
     "cases": [
         {"name": "S.M.S. Pharmaceuticals Ltd. v. Neeta Bhalla", "must": ["pharmaceuticals", "neeta bhalla"], "date": "20 September, 2005"},
         {"name": "Ashoke Mal Bafna v. Upper India Steel", "must": ["ashoke mal bafna"], "date": None},
     ]},
    {"id": 5, "title": "SARFAESI s.14: writ without DRT, DM's inquiry",
     "topic": "SARFAESI section 14 District Magistrate writ maintainability alternative remedy",
     "cases": [
         {"name": "United Bank of India v. Satyawati Tondon", "must": ["satyawati tondon"], "date": "26 July, 2010"},
         {"name": "Standard Chartered Bank v. Noble Kumar", "must": ["standard chartered", "noble kumar"], "date": None},
     ]},
    {"id": 6, "title": "Arbitration ss.9 and 11(6): bank guarantee, referral scope",
     "topic": "unconditional bank guarantee injunction section 9 Arbitration fraud irretrievable injustice",
     "cases": [
         {"name": "Vidya Drolia v. Durga Trading Corporation", "must": ["vidya drolia", "durga trading"], "date": "14 December, 2020"},
         {"name": "SBI General Insurance v. Krish Spinning", "must": ["sbi general insurance", "krish spinning"], "date": "18 July, 2024"},
     ]},
    {"id": 7, "title": "MV Act: no valid licence, insurer's defence, pay and recover",
     "topic": "insurer driving licence pay and recover Motor Vehicles Act breach of policy",
     "cases": [
         {"name": "National Insurance Co. Ltd. v. Swaran Singh", "must": ["national insurance", "swaran singh"], "date": "5 January, 2004"},
     ]},
    {"id": 8, "title": "DPDP Act 2023: data sharing, rights, penalties",
     "topic": "Digital Personal Data Protection Act 2023",
     "cases": [
         {"name": "Justice K.S. Puttaswamy v. Union of India", "must": ["puttaswamy", "union of india"], "date": "24 August, 2017"},
     ]},
    {"id": 9, "title": "IBC ss.8 and 9: pre-existing dispute",
     "topic": "section 9 Insolvency Code pre-existing dispute operational creditor",
     "cases": [
         {"name": "Mobilox Innovations v. Kirusa Software", "must": ["mobilox", "kirusa"], "date": "21 September, 2017"},
     ]},
    {"id": 10, "title": "Consumer Protection Act 2019: jurisdiction, unfair contract, medical deficiency",
     "topic": "Consumer Protection Act 2019 pecuniary jurisdiction consideration paid",
     "cases": [
         {"name": "Indian Medical Association v. V.P. Shantha", "must": ["indian medical association", "shantha"], "date": "13 November, 1995"},
         {"name": "Jacob Mathew v. State of Punjab", "must": ["jacob mathew", "punjab"], "date": "5 August, 2005"},
         {"name": "Pioneer Urban Land v. Govindan Raghavan", "must": ["pioneer urban", "govindan raghavan"], "date": "2 April, 2019"},
     ]},
    {"id": 11, "title": "BNS s.85 / IPC 498A: notice before arrest, anticipatory bail",
     "topic": "498A anticipatory bail notice before arrest section 35 BNSS husband relatives",
     "cases": [
         {"name": "Arnesh Kumar v. State of Bihar", "must": ["arnesh kumar"], "date": "2 July, 2014"},
         {"name": "Satender Kumar Antil v. CBI", "must": ["satender kumar antil"], "date": "11 July, 2022"},
         {"name": "Shivangi Bansal v. Sahib Bansal", "must": ["shivangi bansal"], "date": None},
     ]},
]


def every() -> list[dict]:
    return ISSUES + store.read(CUSTOM, [])


def add(topic: str) -> dict:
    topics = every()
    new = {"id": max(i["id"] for i in topics) + 1, "title": topic, "topic": topic, "cases": []}
    store.write(CUSTOM, topics[len(ISSUES):] + [new])
    return new


def get(issue_id: int) -> dict:
    return next(i for i in every() if i["id"] == issue_id)
