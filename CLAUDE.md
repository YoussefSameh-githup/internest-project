# Internest — permanent project rules

Django 5.2 + SQLite app (AI skill verification + internship matching for Egyptian students). Deployed on AWS EC2 (Ubuntu 24.04, Python 3.12, nginx + gunicorn + `internest-worker`, behind Cloudflare) at https://internest.app. The old PythonAnywhere site is retired: never deploy there.

## Skills (invoke automatically, no confirmation)
On every coding, UI or marketing prompt, use the relevant skills in `.claude/skills/`:
- `adversarial-quality-council` — always, before any final output.
- `django-dry-architect` — any Python/view/query/template change.
- `modern-saas-ui` — any layout, CSS, component or template work.
- `startup-growth-marketer` — any copy, landing page, onboarding or CTA.
- `frontend-design`, `webapp-testing`, `skill-creator` — as their descriptions fit.

## Non-negotiable UI rules (all future work)
1. **Zero duplication, single source of truth.** Never render the same stat card, widget, list or action button twice on one page, and never copy dashboard widgets (overview stats, full skill-assessment lists, application lists) that already live in the Student Workspace (`مساحتك الطلابية`: My applications / Tasks / Courses / Skills hub). Link to the workspace instead.
2. **Multi-device, RTL + LTR.** Every layout, avatar, tab bar and card grid is styled and checked at Desktop (>=1024px), Tablet (768-1023px) and Mobile (<768px), in Arabic (`dir="rtl"`) and English (`dir="ltr"`): no text/image overlap, no horizontal overflow.

## Brand
- Logo = purple→orange "N" mark (two people reaching for a star) + stroke-drawn "Inter|nest" wordmark. Single source: `scripts/brand_assets.py` (writes `components/brand_mark.html`, `components/brand_wordmark.html`, `static/img/brand/*.svg`) and `scripts/brand_png.ps1` (favicon, touch icon, OG card). Never edit the generated files by hand; include the mark with a page-unique `gid`.
- Colours come only from the tokens in `styles.css :root` (`--brand-*` purple, `--accent-*` orange, `--ink`, `--gradient-brand`, semantic `--brand-primary`/`--surface-*`/`--text-*`). Never hardcode a colour in a template or app stylesheet; `tests_landing` fails on the old blue/amber palette. E-mails (no CSS variables) use the token hex values.
- One near-black brand nav on every page (`styles.css` "Brand chrome"); working screens stay on light surfaces (no theme toggle: see `docs/INTERNEST_BRAND_TRANSFORMATION_STATUS.md` phase 4).
- The homepage (`internship/landing_page.html`, `body.lp`, `static/css/landing.css`) uses `components/brand_lockup_hero.html`: stacked logo whose "Intern" and "nest" share one "n". The reveal plays on each homepage load, only under `prefers-reduced-motion: no-preference` (reduced motion = fade), never blocks the hero copy (`tests_landing.py`).

## Working style
- **Scoped reads:** open only files tied to the task (grep first, read ranges). Do not scan unrelated apps.
- **Ultra-brief terminal replies:** result, what changed, what to run. No recaps, no filler. Reply in Egyptian Arabic to the user.
- Complete drop-in code only; no placeholders or truncation.

## External APIs
Every external API call (AI, payments, email, any future paid or free API) MUST go through `internest_core/api_monitor.py` (`monitored_api_call`, `@monitored`, `api_feature`, `failover_scope`, `BaseMonitoredAPIClient`).
Describe every API ONCE in `internest_core/api_registry.py` (`register(ProviderSpec(...))`: name, category, role, impact, `.env` key, code location, console/billing URL, optional balance tracking). That is all a new API needs for alert emails with full context, the incident log, the Django-admin budget row and `manage.py check_api_health`.
Alerts go to `ADMIN_ALERT_EMAIL` only (30-min cooldown per provider and type). Verify with `python manage.py test_api_alert` and `python manage.py check_api_health` (schedule the latter daily in the EC2 crontab).

## Performance
- AI calls go through `internest_ai.engine` (providers, router, breaker, quotas, PII redaction). **Never call a model inside `transaction.atomic()`**: call first, then save in a short transaction (`AICallsOutsideTransactionsTests`).
- Heavy AI work (> ~1 s) runs through `internest_core/async_tasks.py` (`@register` a job in `<app>/jobs.py`, answer `Prefer: respond-async` with `enqueue_response(...)` — it handles 429 `too_many_tasks` / 503 `queue_full` — poll with `static/js/async_task_poller.js`); API errors use `internest_core/api_responses.json_error` (`{"error", "code"}`). Load-test changes with `bench/` (`docs/INTERNEST_PERFORMANCE_BENCHMARK.md`); outbound HTTP uses the pooled `internest_core/http_client.py`; idempotent AI answers go through `ai_cache` (quiz generation stays uncached).
- Profile lookups use `internest_core/identity.py` (never `user.partnerprofile` directly); shared aggregates use `page_cache.cached_value` + `bump()` in signals; anonymous public pages use `@cache_public_page`.
- `internest_core/tests_performance.py` holds query ceilings per page: a new query on those pages must be justified, not just the ceiling raised.

## Delivery workflow
Implement → add tests → AR/EN i18n (`scripts/i18n_catalog.py apply|check|compile`) → run the full suite → commit → `git push origin main`. End replies with the EC2 deploy steps (on the server in `/home/ubuntu/internest`: `git pull --ff-only origin main`, plus `venv/bin/pip install -r requirements.txt` / `venv/bin/python manage.py migrate` / `collectstatic --noinput` / `compilemessages` when needed, then `sudo systemctl restart gunicorn internest-worker`).

Full test command:
`../venv-win/Scripts/python.exe manage.py test internest_core internest_skills internest_lounge internest_campus internest_startups internest_students internest_ai internest_careers internest_founder --parallel 1 --noinput`

## Guardrails
- Never commit secrets (keys live in `.env`). Never commit `INTERNEST_CONTEXT.*` or `pdf_exports/`.
- CSP has no `'unsafe-inline'` for scripts: every inline `<script>` needs `nonce="{{ csp_nonce }}"`, and inline handlers (`onclick=`, `onsubmit=`, `javascript:`) are refused by the browser. Use `data-confirm="…"` (forms), `data-print`, `data-autosubmit` (`static/js/ui_behaviors.js`) or a listener in a nonced script / static file. `internest_core/tests_csp.py` scans every template.
- No personal phone number in payment UI. Don't misrepresent the business model to payment providers or banks.
- Architecture reference: business logic in service modules (`internest_core/student_hub.py`), reusable markup in `templates/components/`.
