#!/usr/bin/env python3
"""
generate_dashboard.py — Reads data/inventory.json → DASHBOARD.md
"""
import json
from pathlib import Path
from datetime import datetime
from collections import defaultdict

DATA_PATH = Path("data/inventory.json")
OUT_PATH  = Path("DASHBOARD.md")

CONFIG_PATH = Path("config.json")


def load_config() -> dict:
    if CONFIG_PATH.exists():
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    return {
        "categories": [
            "Web3/Blockchain", "AI/ML", "Infrastructure",
            "Web Application", "Developer Tools", "WordPress/CMS", "Other"
        ]
    }


CONFIG         = load_config()
CATEGORY_ORDER = CONFIG["categories"]

PRIORITY_EMOJI = {"high": "🔴", "medium": "🟡", "low": "🟢"}
STATUS_EMOJI   = {"active": "✅", "paused": "⏸️", "archived": "📦"}


def load_inventory() -> dict:
    return json.loads(DATA_PATH.read_text(encoding="utf-8"))


# ── KPI Synthèse ──────────────────────────────────────────────────────────────
def render_kpi(projects: list[dict]) -> str:
    total    = len(projects)
    active   = sum(1 for p in projects if p["status"] == "active")
    high     = sum(1 for p in projects if p["priority"] == "high" and p["status"] == "active")
    deployed = sum(1 for p in projects if p.get("vercel_url"))
    issues   = sum(p.get("open_issues", 0) for p in projects)
    blocked  = sum(1 for p in projects if p.get("blockers"))

    return f"""## 📊 KPI Synthèse

| Métrique | Valeur |
|---|---|
| Projets total | {total} |
| Projets actifs | {active} |
| Priorité élevée (actifs) | {high} |
| Déployés sur Vercel | {deployed} |
| Issues GitHub ouvertes | {issues} |
| Projets bloqués | {blocked} |

"""


# ── Tableaux par Catégorie ────────────────────────────────────────────────────
def render_category_tables(projects: list[dict]) -> str:
    by_cat: dict[str, list[dict]] = defaultdict(list)
    for p in projects:
        by_cat[p["category"]].append(p)

    out = "## 🗂️ Tableaux par Catégorie\n\n"
    for cat in CATEGORY_ORDER:
        items = by_cat.get(cat, [])
        if not items:
            continue
        out += f"### {cat}\n\n"
        out += "| Projet | Statut | Priorité | Stack | Vercel | Issues |\n"
        out += "|---|---|---|---|---|---|\n"
        priority_rank = {"high": 0, "medium": 1, "low": 2}
        for p in sorted(items, key=lambda x: priority_rank.get(x["priority"], 9)):
            stack  = ", ".join(p["stack"][:3])
            vercel = f"[🔗]({p['vercel_url']})" if p.get("vercel_url") else "—"
            out += (
                f"| `{p['name']}` "
                f"| {STATUS_EMOJI.get(p['status'], p['status'])} {p['status']} "
                f"| {PRIORITY_EMOJI.get(p['priority'], '')} {p['priority']} "
                f"| {stack} "
                f"| {vercel} "
                f"| {p.get('open_issues', 0)} |\n"
            )
        out += "\n"
    return out


# ── Next Sprint ───────────────────────────────────────────────────────────────
def render_next_sprint(projects: list[dict]) -> str:
    candidates = [
        p for p in projects
        if p["status"] == "active" and p["priority"] == "high"
    ]
    candidates.sort(key=lambda x: -x.get("open_issues", 0))
    top5 = candidates[:5]

    out = "## 🚀 Next Sprint — Top 5 (Actifs & Priorité Élevée)\n\n"
    if not top5:
        return out + "_Aucun projet actif haute priorité détecté._\n\n"

    for i, p in enumerate(top5, 1):
        last     = p.get("last_commit", "N/A")
        if last and "T" in str(last):
            last = last.split("T")[0]
        blockers = ", ".join(p["blockers"])     if p["blockers"]     else "—"
        deps     = ", ".join(p["dependencies"]) if p["dependencies"] else "—"
        out += (
            f"### {i}. `{p['name']}`\n"
            f"- **Catégorie** : {p['category']}\n"
            f"- **Stack** : {', '.join(p['stack'])}\n"
            f"- **Dernier commit** : {last}\n"
            f"- **Issues ouvertes** : {p.get('open_issues', 0)}\n"
            f"- **Blockers** : {blockers}\n"
            f"- **Dépendances** : {deps}\n"
        )
        if p.get("vercel_url"):
            out += f"- **URL** : [{p['vercel_url']}]({p['vercel_url']})\n"
        out += "\n"
    return out


# ── Blockers & Dependencies ───────────────────────────────────────────────────
def render_blockers(projects: list[dict]) -> str:
    blocked     = [p for p in projects if p.get("blockers")]
    deps_listed = [p for p in projects if p.get("dependencies")]

    out = "## 🚧 Blockers & Dependencies\n\n"
    if not blocked and not deps_listed:
        return out + "_Aucun blocker ni dépendance externe détectés._\n\n"

    if blocked:
        out += "### Blockers actifs\n\n"
        out += "| Projet | Blocker(s) |\n|---|---|\n"
        for p in blocked:
            out += f"| `{p['name']}` | {' · '.join(p['blockers'])} |\n"
        out += "\n"

    if deps_listed:
        out += "### Dépendances inter-projets\n\n"
        out += "| Projet | Dépend de |\n|---|---|\n"
        for p in deps_listed:
            out += f"| `{p['name']}` | {', '.join(p['dependencies'])} |\n"
        out += "\n"
    return out


# ── Conflits Détectés ─────────────────────────────────────────────────────────
def render_conflicts(conflicts: list[dict]) -> str:
    out = "## ⚠️ Conflits Détectés\n\n"
    if not conflicts:
        return out + "_Aucun conflit détecté._\n\n"
    for c in conflicts:
        out += f"- {c['message']}\n"
        if "projects" in c:
            out += f"  - Projets concernés : {', '.join(f'`{n}`' for n in c['projects'])}\n"
    return out + "\n"


# ── Main ───────────────────────────────────────────────────────────────────────
def main() -> None:
    data          = load_inventory()
    projects: list[dict]  = data["projects"]
    conflicts: list[dict] = data.get("conflicts", [])
    generated_at          = data.get("generated_at", "N/A")

    try:
        dt = datetime.fromisoformat(generated_at).strftime("%d %b %Y — %H:%M UTC")
    except Exception:
        dt = generated_at

    doc = f"""# 🗃️ Dashboard Projets

> Généré le {dt} · Source : `data/inventory.json`

"""
    doc += render_kpi(projects)
    doc += render_category_tables(projects)
    doc += render_next_sprint(projects)
    doc += render_blockers(projects)
    doc += render_conflicts(conflicts)

    OUT_PATH.write_text(doc, encoding="utf-8")
    print(f"✅ Dashboard → {OUT_PATH}")


if __name__ == "__main__":
    main()
