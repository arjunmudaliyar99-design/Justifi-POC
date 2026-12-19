"""Import the landmark judgments for all 11 issues into the source library.

Run:  .venv\\Scripts\\python -m scripts.import_issues
"""
import json

from app import issues, library, scraper

report = []
existing = {d["title"].lower(): d for d in library.listing()}

for issue in issues.ISSUES:
    if not issue["cases"]:
        report.append({"issue": issue["id"], "case": "-", "result": "no judgments set; use the Updates tab"})
        continue
    for case in issue["cases"]:
        already = next((d for t, d in existing.items() if all(w in t for w in case["must"])), None)
        if already:
            report.append({"issue": issue["id"], "case": case["name"], "result": "already in library"})
            continue
        try:
            hit = scraper.find_judgment(case)
            if not hit:
                report.append({"issue": issue["id"], "case": case["name"], "result": "NOT FOUND (no title matched exactly)"})
                continue
            d = scraper.fetch(hit["url"])
            if len(d["text"]) < 2000:
                report.append({"issue": issue["id"], "case": case["name"], "result": f"SKIPPED: page had too little text ({len(d['text'])} chars)"})
                continue
            s = library.add(d["title"], d["court"], d["year"], "", d["text"], issue=issue["id"], url=hit["url"], blocks=d.get("blocks"))
            flag = "" if case.get("date") else "  (date not pinned: check it is the final judgment)"
            report.append({"issue": issue["id"], "case": case["name"],
                           "result": f"imported: {d['title']} ({s['paragraph_count']} paras){flag}"})
        except Exception as e:  # report and carry on
            report.append({"issue": issue["id"], "case": case["name"], "result": f"ERROR: {e}"})

for r in report:
    print(f"#{r['issue']:<3} {r['case'][:45]:<45} {r['result']}")
print(json.dumps({"library_size": len(library.listing())}))
