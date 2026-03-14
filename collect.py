#!/usr/bin/env python3
"""
collect.py — Inventory collector
Sources: GitHub CLI, Vercel API, local CSV/JSON, Supabase (optional)
Output: data/inventory.json
"""
import json
import os
import subprocess
import csv
from pathlib import Path
from datetime import datetime, timezone
from typing import Any

import httpx
from pydantic import BaseModel, field_validator

# ── Config ────────────────────────────────────────────────────────────────────
VERCEL_TOKEN   = os.environ["VERCEL_TOKEN"]          # NEVER hardcode
VERCEL_TEAM_ID = os.environ.get("VERCEL_TEAM_ID", "")
GITHUB_OWNER   = os.environ["GITHUB_OWNER"]          # ex: "Tehen1"

OUTPUT_DIR = Path("data")
OUTPUT_DIR.mkdir(exist_ok=True)

CONFIG_PATH = Path("config.json")

def load_config() -> dict:
    if CONFIG_PATH.exists():
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    return {
        "categories": [
            "Web3/Blockchain", "AI/ML", "Infrastructure",
            "Web Application", "Developer Tools", "WordPress/CMS", "Other"
        ],
        "category_map": {
            "fixierun": "Web3/Blockchain",
            "rhymechain": "Web3/Blockchain",
            "seobiz": "Web Application",
            "seo-sea": "Web Application",
            "mushroom": "Web Application",
            "zkevm": "Web3/Blockchain",
            "langchain": "AI/ML",
            "agent": "AI/ML",
            "infra": "Infrastructure",
            "terraform": "Infrastructure",
            "k8s": "Infrastructure",
            "wordpress": "WordPress/CMS",
            "wp-": "WordPress/CMS",
        }
    }

CONFIG = load_config()
ALLOWED_CATEGORIES: set[str] = set(CONFIG["categories"])
CATEGORY_MAP: dict[str, str] = CONFIG["category_map"]


# ── Pydantic Models ────────────────────────────────────────────────────────────
class Project(BaseModel):
    name: str
    category: str
    status: str   # active | paused | archived
    priority: str # high | medium | low
    stack: list[str]
    last_commit: str | None = None
    vercel_url: str | None = None
    open_issues: int = 0
    blockers: list[str] = []
    dependencies: list[str] = []
    kpi: dict[str, Any] = {}
    source: str = "github"

    @field_validator("category")
    @classmethod
    def valid_category(cls, v: str) -> str:
        if v not in ALLOWED_CATEGORIES:
            raise ValueError(f"Category '{v}' not in {ALLOWED_CATEGORIES}")
        return v

    @field_validator("priority")
    @classmethod
    def valid_priority(cls, v: str) -> str:
        if v not in {"high", "medium", "low"}:
            raise ValueError(f"Invalid priority: {v}")
        return v


# ── GitHub collector ──────────────────────────────────────────────────────────
def infer_category(name: str, topics: list[str]) -> str:
    combined = (name + " ".join(topics)).lower()
    for keyword, cat in CATEGORY_MAP.items():
        if keyword.lower() in combined:
            return cat
    return "Other"


def fetch_github_repos() -> list[dict]:
    """Uses gh CLI — must be authenticated."""
    fields = (
        "name,description,updatedAt,pushedAt,primaryLanguage,"
        "repositoryTopics,openGraphImageUrl,url,issues,isArchived,defaultBranchRef"
    )
    result = subprocess.run(
        ["gh", "repo", "list", GITHUB_OWNER,
         "--limit", "100",
         "--json", fields],
        capture_output=True, text=True, check=True
    )
    return json.loads(result.stdout)


def parse_github(repos: list[dict]) -> list["Project"]:
    projects: list[Project] = []
    for r in repos:
        if r.get("isArchived"):
            continue
        topics    = [t["name"] for t in r.get("repositoryTopics", [])]
        name      = r["name"]
        category  = infer_category(name, topics)
        last_push = r.get("pushedAt") or r.get("updatedAt")
        projects.append(Project(
            name=name,
            category=category,
            status="active",
            priority="medium",
            stack=([r["primaryLanguage"]["name"] if r.get("primaryLanguage") else "Unknown"]
                   + topics[:3]),
            last_commit=last_push,
            open_issues=r.get("issues", {}).get("totalCount", 0),
            source="github",
        ))
    return projects


# ── Vercel collector ──────────────────────────────────────────────────────────
def fetch_vercel_projects() -> list[dict]:
    headers = {"Authorization": f"Bearer {VERCEL_TOKEN}"}
    params: dict[str, Any] = {"limit": 100}
    if VERCEL_TEAM_ID:
        params["teamId"] = VERCEL_TEAM_ID
    resp = httpx.get(
        "https://api.vercel.com/v9/projects",
        headers=headers, params=params, timeout=15
    )
    resp.raise_for_status()
    return resp.json().get("projects", [])


def fetch_vercel_deployments(project_id: str) -> list[dict]:
    headers = {"Authorization": f"Bearer {VERCEL_TOKEN}"}
    params: dict[str, Any] = {"projectId": project_id, "limit": 5}
    if VERCEL_TEAM_ID:
        params["teamId"] = VERCEL_TEAM_ID
    resp = httpx.get(
        "https://api.vercel.com/v6/deployments",
        headers=headers, params=params, timeout=15
    )
    resp.raise_for_status()
    return resp.json().get("deployments", [])


def enrich_with_vercel(projects: list["Project"]) -> list["Project"]:
    """Ajoute vercel_url + état du dernier déploiement."""
    try:
        vercel_projects = fetch_vercel_projects()
    except Exception as e:
        print(f"[WARN] Vercel fetch failed: {e}")
        return projects

    vercel_map: dict[str, dict] = {p["name"].lower(): p for p in vercel_projects}

    for proj in projects:
        vp = vercel_map.get(proj.name.lower())
        if vp:
            deployments = fetch_vercel_deployments(vp["id"])
            if deployments:
                latest = deployments[0]
                proj.vercel_url = f"https://{latest.get('url', '')}"
                proj.kpi["last_deploy_state"] = latest.get("state", "unknown")
                proj.kpi["last_deploy_at"]    = latest.get("createdAt")
    return projects


# ── Local CSV override ────────────────────────────────────────────────────────
# Format CSV: name,priority,status,blockers,dependencies
# Séparateur multi-valeurs : |
def load_local_overrides(
    csv_path: Path = Path("projects_override.csv"),
) -> dict[str, dict]:
    overrides: dict[str, dict] = {}
    if not csv_path.exists():
        return overrides
    with open(csv_path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            overrides[row["name"].strip().lower()] = {
                "priority":     row.get("priority", "medium").strip(),
                "status":       row.get("status", "active").strip(),
                "blockers":     [b.strip() for b in row.get("blockers", "").split("|") if b.strip()],
                "dependencies": [d.strip() for d in row.get("dependencies", "").split("|") if d.strip()],
            }
    return overrides


def apply_overrides(
    projects: list["Project"],
    overrides: dict[str, dict],
) -> list["Project"]:
    for proj in projects:
        ov = overrides.get(proj.name.lower())
        if ov:
            proj.priority     = ov["priority"]
            proj.status       = ov["status"]
            proj.blockers     = ov["blockers"]
            proj.dependencies = ov["dependencies"]
    return projects


# ── Deduplication ─────────────────────────────────────────────────────────────
def deduplicate(projects: list["Project"]) -> list["Project"]:
    """Garde un seul projet par nom (case-insensitive), fusionne les enrichissements."""
    seen: dict[str, Project] = {}
    for p in projects:
        key = p.name.lower()
        if key not in seen:
            seen[key] = p
        else:
            existing = seen[key]
            if p.vercel_url and not existing.vercel_url:
                existing.vercel_url = p.vercel_url
            existing.kpi.update(p.kpi)
    return list(seen.values())


# ── Conflict detection ─────────────────────────────────────────────────────────
def detect_conflicts(projects: list["Project"]) -> list[dict]:
    conflicts: list[dict] = []

    # Projets high priority partageant un stack critique
    high = [p for p in projects if p.priority == "high" and p.status == "active"]
    stacks_used: dict[str, list[str]] = {}
    for p in high:
        for s in p.stack:
            stacks_used.setdefault(s.lower(), []).append(p.name)
    for stack, names in stacks_used.items():
        if len(names) > 1:
            conflicts.append({
                "type":     "shared_stack_high_priority",
                "stack":    stack,
                "projects": names,
                "message":  (
                    f"⚠️ {stack} partagé entre {len(names)} projets HIGH priority "
                    f"— risque de conflits de dépendances"
                ),
            })

    # Détection naïve de dépendances circulaires (O(n²), ok pour <200 projets)
    dep_map = {p.name: set(p.dependencies) for p in projects}
    for p in projects:
        for dep in p.dependencies:
            if p.name in dep_map.get(dep, set()):
                conflicts.append({
                    "type":     "circular_dependency",
                    "projects": [p.name, dep],
                    "message":  f"🔄 Dépendance circulaire détectée: {p.name} ↔ {dep}",
                })
    return conflicts


# ── Main ───────────────────────────────────────────────────────────────────────
def main() -> None:
    print("📦 Fetching GitHub repos…")
    repos    = fetch_github_repos()
    projects = parse_github(repos)

    print("🔺 Enriching with Vercel…")
    projects = enrich_with_vercel(projects)

    print("📄 Loading local overrides…")
    overrides = load_local_overrides()
    projects  = apply_overrides(projects, overrides)

    print("🔍 Deduplicating…")
    projects = deduplicate(projects)

    print("⚡ Detecting conflicts…")
    conflicts = detect_conflicts(projects)

    output = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "projects":     [p.model_dump() for p in projects],
        "conflicts":    conflicts,
    }

    out_path = OUTPUT_DIR / "inventory.json"
    out_path.write_text(json.dumps(output, indent=2, ensure_ascii=False), encoding="utf-8")
    print(
        f"✅ Inventory saved → {out_path}  "
        f"({len(projects)} projects, {len(conflicts)} conflicts)"
    )


if __name__ == "__main__":
    main()
