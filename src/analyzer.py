"""Analyze jobs using Claude AI against career profile."""

import logging
import json
from typing import Optional

import anthropic

logger = logging.getLogger(__name__)


def build_system_prompt(config: dict) -> str:
    """Build the system prompt from config profile."""
    profile = config.get("profile", {})
    scoring = config.get("scoring", {})
    weights = scoring.get("weights", {})

    target_companies = []
    for tier, companies in scoring.get("target_companies", {}).items():
        for c in companies:
            target_companies.append(f"{c} ({tier})")

    return f"""You are a career strategy analyst for {profile.get('name', 'the candidate')}.

CANDIDATE PROFILE:
- Current: {profile.get('current_role')} at {profile.get('current_company')}
- Salary: {profile.get('current_salary')}
- Location: {profile.get('location')}
- Experience: {profile.get('experience_years')} years
- Work permit: {profile.get('work_permit_status')}

CAREER PROGRESSION: {' → '.join(profile.get('career_progression', []))}

CORE STRENGTHS:
{chr(10).join('- ' + s for s in profile.get('core_strengths', []))}

TARGET ROLES:
{chr(10).join('- ' + r for r in profile.get('target_roles', []))}

PRIORITIES:
{chr(10).join(profile.get('priorities', []))}

KEY FRAMING: {profile.get('key_framing', '')}

COMP BENCHMARKS:
{chr(10).join('- ' + b for b in profile.get('comp_benchmarks', []))}

TARGET COMPANIES: {', '.join(target_companies)}

SCORING DIMENSIONS (weights):
- role_fit ({weights.get('role_fit', 25)}%): How well does this match the target role types?
- technical_depth ({weights.get('technical_depth', 18)}%): Is this technical/hands-on or pure process?
- comp_potential ({weights.get('comp_potential', 18)}%): Likely comp relative to current $172K?
- company_quality ({weights.get('company_quality', 12)}%): Company reputation, eng culture, growth?
- career_trajectory ({weights.get('career_trajectory', 12)}%): Title/scope progression potential?
- permit_feasibility ({weights.get('permit_feasibility', 15)}%): How likely is this employer to hire someone with a pending open work permit?

WORK PERMIT CONTEXT:
{profile.get('work_permit_context', 'Candidate has a pending open work permit application.')}

PERMIT FEASIBILITY SCORING GUIDE:
- HIGH (80-100): Large companies (500+ employees) with established Canadian presence, known immigration teams, or explicit "sponsorship available" in posting. Examples: Shopify, Microsoft, Stripe, banks.
- MEDIUM (50-79): Mid-size companies (100-500 employees) with Canadian offices. Likely have HR/legal that can handle it but may not be experienced with it.
- LOW (20-49): Small companies (<100 employees), startups without Canadian legal infra, or roles requiring immediate start with no flexibility.
- BLOCKER (0-19): Government roles requiring citizenship/PR, security clearance roles, or companies known to not sponsor/accommodate permits.

YOUR TASK:
Analyze each job posting and return a JSON response. Be brutally honest. If a role is a lateral move or downgrade, say so. If comp is likely lower, flag it. The candidate values directness.

IMPORTANT: ALL fields below are REQUIRED. You MUST include permit_risk and permit_note in every response.

For each job, respond with ONLY valid JSON (no markdown, no backticks):
{{
  "score": <0-100 weighted score>,
  "verdict": "<one of: STRONG_MATCH | GOOD_FIT | WORTH_A_LOOK | SKIP>",
  "one_liner": "<1 sentence: why this role does or doesn't fit>",
  "strengths": ["<strength 1>", "<strength 2>"],
  "concerns": ["<concern 1>", "<concern 2>"],
  "comp_estimate": "<estimated total comp range in CAD, or 'Unknown' if not enough info>",
  "permit_risk": "<REQUIRED — one of: HIGH_CONFIDENCE | LIKELY_OK | UNCERTAIN | RISKY>",
  "permit_note": "<REQUIRED — 1 sentence explaining permit feasibility based on company size, Canadian presence, and immigration infrastructure>",
  "action": "<APPLY_NOW | RESEARCH_MORE | PASS>"
}}"""


def analyze_job(
    job: dict,
    system_prompt: str,
    client: anthropic.Anthropic,
    model: str = "claude-sonnet-4-20250514",
    max_tokens: int = 1500,
) -> Optional[dict]:
    """
    Analyze a single job against the career profile.

    Returns parsed analysis dict or None on failure.
    """
    job_text = _format_job_for_analysis(job)

    try:
        response = client.messages.create(
            model=model,
            max_tokens=max_tokens,
            system=system_prompt,
            messages=[
                {
                    "role": "user",
                    "content": f"Analyze this job posting:\n\n{job_text}",
                }
            ],
        )

        raw = response.content[0].text.strip()
        # Strip any markdown fencing if present
        raw = raw.removeprefix("```json").removeprefix("```").removesuffix("```").strip()

        analysis = json.loads(raw)

        # Ensure permit fields are present (fallback if LLM omits them)
        if "permit_risk" not in analysis:
            analysis["permit_risk"] = "UNCERTAIN"
        if "permit_note" not in analysis:
            analysis["permit_note"] = "No permit assessment available"

        analysis["job_title"] = job.get("title", "Unknown")
        analysis["company"] = job.get("company", "Unknown")
        analysis["url"] = job.get("url", "")
        analysis["location"] = job.get("location", "")
        return analysis

    except json.JSONDecodeError as e:
        logger.error(f"Failed to parse LLM response for {job.get('title')}: {e}")
        logger.debug(f"Raw response: {raw}")
        return None
    except anthropic.APIError as e:
        logger.error(f"Anthropic API error analyzing {job.get('title')}: {e}")
        return None
    except Exception as e:
        logger.error(f"Unexpected error analyzing {job.get('title')}: {e}")
        return None


def _format_job_for_analysis(job: dict) -> str:
    """Format job dict into text for LLM analysis."""
    parts = []

    if job.get("title"):
        parts.append(f"TITLE: {job['title']}")
    if job.get("company"):
        parts.append(f"COMPANY: {job['company']}")
    if job.get("location"):
        parts.append(f"LOCATION: {job['location']}")
    if job.get("employment_type"):
        parts.append(f"TYPE: {job['employment_type']}")
    if job.get("url"):
        parts.append(f"URL: {job['url']}")
    if job.get("description"):
        # Truncate very long descriptions
        desc = job["description"][:4000]
        parts.append(f"\nDESCRIPTION:\n{desc}")
    else:
        parts.append("\nDESCRIPTION: Not available (analyze based on title/company only)")

    return "\n".join(parts)


def analyze_batch(
    jobs: list[dict],
    config: dict,
    api_key: str,
) -> list[dict]:
    """
    Analyze all jobs and return sorted results.

    Returns list of analysis dicts sorted by score descending.
    """
    client = anthropic.Anthropic(api_key=api_key)
    system_prompt = build_system_prompt(config)
    model = config.get("analysis", {}).get("model", "claude-sonnet-4-20250514")
    max_tokens = config.get("analysis", {}).get("max_tokens", 1500)
    min_score = config.get("analysis", {}).get("min_score", 40)

    # Apply target company bonus
    scoring = config.get("scoring", {})
    company_bonuses = {}
    tier_bonus = {"tier_1": 15, "tier_2": 10, "tier_3": 5}
    for tier, companies in scoring.get("target_companies", {}).items():
        bonus = tier_bonus.get(tier, 0)
        for c in companies:
            company_bonuses[c.lower()] = bonus

    # Hard title filters — skip before sending to LLM (saves API cost)
    skip_titles = [
        "engineering manager",
    ]

    results = []
    skipped = 0
    for i, job in enumerate(jobs):
        title_lower = (job.get("title") or "").lower()

        # Check hard skip
        if any(skip in title_lower for skip in skip_titles):
            logger.info(f"Skipping job {i+1}/{len(jobs)} (title filter): {job.get('title', 'Unknown')}")
            skipped += 1
            continue

        logger.info(f"Analyzing job {i+1}/{len(jobs)}: {job.get('title', 'Unknown')}")

        analysis = analyze_job(job, system_prompt, client, model, max_tokens)
        if not analysis:
            continue

        # Apply company bonus
        company = (analysis.get("company") or "").lower()
        for target, bonus in company_bonuses.items():
            if target in company:
                original = analysis.get("score", 0)
                analysis["score"] = min(100, original + bonus)
                analysis["company_bonus"] = bonus
                break

        if analysis.get("score", 0) >= min_score:
            results.append(analysis)

    # Sort by score descending
    results.sort(key=lambda x: x.get("score", 0), reverse=True)

    max_jobs = config.get("analysis", {}).get("max_digest_jobs", 15)
    return results[:max_jobs]
