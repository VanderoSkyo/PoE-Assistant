"""
build_health.py - turns the raw defensive numbers of a build into a short, prioritised list of findings.

The thresholds are rough community rules of thumb for endgame content, not exact science - they are meant to
point at the weakest spots of a build, and are all in one place so they are easy to tune.
"""

BAD, WARN, INFO, OK = "bad", "warn", "info", "ok"

MAX_HIT_BAD = 8000          # smallest "max hit" of any damage type below this is a serious weakness
MAX_HIT_WARN = 16000
EHP_WARN = 25000
RELATIVE_GAP = 0.45         # weakest damage type below 45% of the strongest one


def _fmt(n):
    return f"{n:,.0f}"


def assess(h):
    """h: dict from PoBEngine.health(). Returns a list of dicts {level, title, detail} sorted by importance."""
    findings = []

    def add(level, title, detail=""):
        findings.append({"level": level, "title": title, "detail": detail})

    # --- elemental resistances
    for key, label in (("Fire", "Fire"), ("Cold", "Cold"), ("Lightning", "Lightning")):
        cur = h.get(f"{key}Resist")
        cap = h.get(f"{key}ResistMax", 75)
        if cur is None:
            continue
        if cur < cap:
            add(BAD, f"{label} resistance below the cap", f"{cur:.0f}% (cap {cap:.0f}%) - {cap - cur:.0f}% missing.")
    chaos = h.get("ChaosResist")
    if chaos is not None:
        if chaos < 0:
            add(WARN, "Negative chaos resistance", f"{chaos:.0f}% - chaos damage is common in endgame content.")
        elif chaos < 30:
            add(INFO, "Low chaos resistance", f"{chaos:.0f}%.")

    # --- maximum hit that can be survived, per damage type
    hits = {name: h.get(f"{name}MaximumHitTaken") for name in ("Physical", "Fire", "Cold", "Lightning", "Chaos")}
    hits = {k: v for k, v in hits.items() if v}
    if hits:
        weakest = min(hits, key=hits.get)
        strongest = max(hits, key=hits.get)
        low, high = hits[weakest], hits[strongest]
        summary = ", ".join(f"{k} {_fmt(v)}" for k, v in sorted(hits.items(), key=lambda kv: kv[1]))
        if low < MAX_HIT_BAD:
            add(BAD, f"Very low max hit ({weakest})", f"You survive only {_fmt(low)} {weakest.lower()} damage in one hit. {summary}.")
        elif low < MAX_HIT_WARN:
            add(WARN, f"Low max hit ({weakest})", f"{_fmt(low)} {weakest.lower()} damage in one hit. {summary}.")
        else:
            add(OK, "Max hit is healthy", summary + ".")
        if low < RELATIVE_GAP * high and low >= MAX_HIT_WARN:
            add(WARN, f"Uneven protection: {weakest} is the weak spot",
                f"{_fmt(low)} vs {_fmt(high)} for {strongest} - about {high / low:.1f}x less.")

    ehp = h.get("TotalEHP")
    if ehp is not None and ehp < EHP_WARN:
        add(WARN, "Low effective health pool", f"{_fmt(ehp)} EHP (Path of Building's estimate).")

    # --- avoidance
    sup = h.get("EffectiveSpellSuppressionChance")
    if sup is not None and 0 < sup < 100:
        add(WARN, "Spell suppression is not capped", f"{sup:.0f}% (cap 100%).")
    elif sup is not None and sup >= 100:
        add(OK, "Spell suppression is capped")

    ailments = []
    for key, label in (("Freeze", "Freeze"), ("Shock", "Shock"), ("Ignite", "Ignite"), ("Chill", "Chill"),
                       ("Bleed", "Bleed"), ("Poison", "Poison"), ("Stun", "Stun")):
        v = h.get(f"{key}AvoidChance")
        if v is not None and v < 100:
            ailments.append((label, v))
    if ailments:
        names = ", ".join(f"{l} {v:.0f}%" for l, v in ailments)
        level = WARN if any(l in ("Freeze", "Shock") for l, _ in ailments) else INFO
        add(level, "Not immune to some ailments", names + ".")
    elif any(h.get(f"{k}AvoidChance") is not None for k in ("Freeze", "Shock", "Ignite")):
        add(OK, "Immune to the common ailments")

    curse = h.get("CurseAvoidChance")
    if curse is not None and curse < 100:
        add(INFO, "Curses can be applied to you", f"{curse:.0f}% avoidance.")

    # --- recovery
    degen = h.get("TotalBuildDegen") or 0
    net = h.get("NetLifeRegen")
    if degen > 0 and net is not None and net < 0:
        add(WARN, "Life is draining faster than it regenerates", f"Net {net:,.0f} life per second (degeneration {_fmt(degen)}).")

    # --- physical mitigation
    phys_red = h.get("PhysicalDamageReduction")
    if phys_red is not None and hits.get("Physical") and hits["Physical"] < 0.6 * max(hits.values()):
        add(INFO, "Physical damage hurts most", f"Armour gives {phys_red:.0f}% reduction.")

    order = {BAD: 0, WARN: 1, INFO: 2, OK: 3}
    findings.sort(key=lambda f: order[f["level"]])
    return findings
