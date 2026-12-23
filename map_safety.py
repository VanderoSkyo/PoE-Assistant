"""
map_safety.py - rates the modifiers of a map (copied in game) against the numbers of the current build.

Every rule is a small function that looks at the build's defensive/offensive profile (from PoBEngine.health())
and returns a finding. The rule set covers the most common map modifiers; unknown ones are listed as "not rated".
Thresholds are rough rules of thumb - they point at risks, they do not predict deaths.
"""
import re

from build_health import BAD, WARN, INFO, OK

ELEMENTS = ("Fire", "Cold", "Lightning")


class Ctx:
    """Handy view on the build numbers."""

    def __init__(self, h):
        self.h = h or {}
        g = self.h.get
        self.flags = set(g("flags", []) or [])
        self.hit = {t: g(f"{t}HitAverage", 0) or 0 for t in ("Physical", "Fire", "Cold", "Lightning", "Chaos")}
        hit_total = sum(self.hit.values())
        self.elem_share = sum(self.hit[e] for e in ELEMENTS) / hit_total if hit_total else 0
        self.phys_share = self.hit["Physical"] / hit_total if hit_total else 0
        hit_dps, dot = g("TotalDPS", 0) or 0, g("TotalDot", 0) or 0
        self.hit_share = hit_dps / (hit_dps + dot) if (hit_dps + dot) else 0

    def res_missing(self, element):
        cur = self.h.get(f"{element}Resist")
        cap = self.h.get(f"{element}ResistMax", 75)
        return 0 if cur is None else max(0, cap - cur)

    def max_hit(self, damage_type):
        return self.h.get(f"{damage_type}MaximumHitTaken") or 0

    def weakest_max_hit(self):
        vals = [self.max_hit(t) for t in ("Physical", "Fire", "Cold", "Lightning", "Chaos") if self.max_hit(t)]
        return min(vals) if vals else 0


def _f(level, title, detail=""):
    return {"level": level, "title": title, "detail": detail}


# ------------------------------------------------------------------ rules: (regex, handler(match, ctx) -> finding|None)
def r_extra_damage(m, c):
    elem = m.group("elem")
    pct = m.group("pct")
    if elem == "Chaos":
        chaos = c.h.get("ChaosResist", 0)
        mh = c.max_hit("Chaos")
        if chaos < 0:
            return _f(BAD, f"{pct}% extra damage as Chaos", f"Your chaos resistance is {chaos:.0f}% - chaos hits will hurt a lot (max hit {mh:,.0f}).")
        if mh and mh < 12000:
            return _f(WARN, f"{pct}% extra damage as Chaos", f"Chaos max hit is only {mh:,.0f}.")
        return _f(OK, f"{pct}% extra damage as Chaos", f"Chaos resistance {chaos:.0f}% is fine.")
    miss = c.res_missing(elem)
    mh = c.max_hit(elem)
    if miss:
        return _f(BAD, f"{pct}% extra damage as {elem}", f"{elem} resistance is {miss:.0f}% below the cap.")
    if mh and mh < 12000:
        return _f(WARN, f"{pct}% extra damage as {elem}", f"{elem} max hit is only {mh:,.0f}.")
    return _f(OK, f"{pct}% extra damage as {elem}", f"{elem} resistance is capped.")


def r_reflect(m, c):
    kind = m.group("kind")
    pct = m.group("pct")
    share = c.elem_share if kind == "Elemental" else c.phys_share
    if c.hit_share < 0.3 or share < 0.3:
        return _f(OK, f"Monsters reflect {pct}% {kind} damage", "Your damage is mostly not of that type or comes from damage over time.")
    level = BAD if share > 0.6 and c.hit_share > 0.6 else WARN
    return _f(level, f"Monsters reflect {pct}% {kind} damage",
              f"About {share * 100:.0f}% of your hit damage is {kind.lower()} - reflected damage can be dangerous.")


def r_no_regen(m, c):
    regen = (c.h.get("LifeRegenRecovery") or 0) + (c.h.get("EnergyShieldRegenRecovery") or 0)
    life = (c.h.get("Life") or 0) + (c.h.get("EnergyShield") or 0)
    if life and regen / life > 0.02:
        return _f(WARN, "Players cannot regenerate", f"You regenerate {regen:,.0f} per second ({regen / life * 100:.1f}% of your pool) - that is lost.")
    return _f(OK, "Players cannot regenerate", "Your build does not rely much on regeneration.")


def r_less_recovery(m, c):
    level = WARN if int(m.group("pct")) >= 40 else INFO
    return _f(level, f"{m.group('pct')}% less recovery rate", "Regeneration, leech and flask recovery will be slower.")


def r_max_res(m, c):
    drop = int(m.group("pct"))
    cap = c.h.get("FireResistMax") or 75
    more = drop / max(1, 100 - cap) * 100
    level = BAD if more >= 30 else WARN
    return _f(level, f"-{drop}% maximum resistances",
              f"Your maximum resistances drop from {cap:.0f}% to {cap - drop:.0f}% - about {more:.0f}% more elemental damage taken.")


def r_cannot_leech(m, c):
    what = m.group("what")
    rate = c.h.get("LifeLeechGainRate" if what == "Life" else "ManaLeechGainRate") or 0
    if rate > 0:
        return _f(WARN, f"Cannot leech {what}", f"Your build leeches {what.lower()} ({rate:,.0f} per second).")
    return _f(OK, f"Cannot leech {what}", "Your build does not use it.")


CURSE_NOTES = {
    "Temporal Chains": "Slows your actions - very dangerous for most builds.",
    "Elemental Weakness": "Lowers your elemental resistances - check that you have spare resistance.",
    "Vulnerability": "You take more physical damage.",
    "Enfeeble": "Your damage and accuracy drop.",
    "Punishment": "You take more damage from melee-like hits.",
    "Conductivity": "Lowers your lightning resistance.", "Flammability": "Lowers your fire resistance.",
    "Frostbite": "Lowers your cold resistance.",
}


def r_cursed(m, c):
    curse = m.group("curse").strip()
    avoid = c.h.get("CurseAvoidChance") or 0
    if avoid >= 100:
        return _f(OK, f"Cursed with {curse}", "You are immune to curses. If that comes from a flask, keep it running.")
    level = BAD if curse in ("Temporal Chains", "Elemental Weakness") else WARN
    return _f(level, f"Cursed with {curse}", CURSE_NOTES.get(curse, "You are not immune to curses."))


def r_crit(m, c):
    wk = c.weakest_max_hit()
    level = WARN if 0 < wk < 12000 else INFO
    return _f(level, "Monsters hit harder (critical strikes)", f"Your weakest max hit is {wk:,.0f}." if wk else "")


def r_speed(m, c):
    wk = c.weakest_max_hit()
    level = WARN if 0 < wk < 12000 else INFO
    return _f(level, f"Monsters are faster ({m.group(0)})", "More hits per second - mitigation and recovery matter more.")


def r_projectiles(m, c):
    sup = c.h.get("EffectiveSpellSuppressionChance") or 0
    return _f(WARN if sup < 100 else INFO, f"Monsters fire {m.group('n')} additional projectiles",
              f"Spell suppression is {sup:.0f}%." if sup < 100 else "")


GROUND = {"burning": ("Ignite", "IgniteAvoidChance"), "chilled": ("Chill", "ChillAvoidChance"),
          "shocked": ("Shock", "ShockAvoidChance")}


def r_ground(m, c):
    name, key = GROUND[m.group("kind")]
    avoid = c.h.get(key)
    if avoid is not None and avoid >= 100:
        return _f(OK, f"Patches of {m.group('kind')} ground", f"You are immune to {name}.")
    return _f(WARN, f"Patches of {m.group('kind')} ground", f"You are not immune to {name} ({(avoid or 0):.0f}% avoidance).")


AILMENTS = {"Poison": "PoisonAvoidChance", "Bleed": "BleedAvoidChance", "Blind": "BlindAvoidChance",
            "Freeze": "FreezeAvoidChance", "Ignite": "IgniteAvoidChance", "Shock": "ShockAvoidChance"}


def r_ailment(m, c):
    name = m.group("ail").capitalize()
    key = AILMENTS.get(name)
    avoid = c.h.get(key) if key else None
    if avoid is not None and avoid >= 100:
        return _f(OK, f"Monsters inflict {name}", f"You are immune to {name}.")
    extra = ""
    if name == "Poison" and (c.h.get("ChaosResist") or 0) < 0:
        extra = " Negative chaos resistance makes poison worse."
    return _f(WARN, f"Monsters inflict {name}", f"You are not immune ({(avoid or 0):.0f}% avoidance).{extra}")


def r_less_aoe(m, c):
    if "area" in c.flags:
        return _f(WARN, f"{m.group('pct')}% less Area of Effect", "Your main skill uses area of effect.")
    return _f(OK, f"{m.group('pct')}% less Area of Effect", "Your main skill does not depend on area of effect.")


def r_less_defence(m, c):
    return _f(INFO, f"{m.group('pct')}% less {m.group('what')}", "Your mitigation from it is reduced.")


def r_ailment_avoid(m, c):
    ail_dps = (c.h.get("IgniteDPS") or 0) / (c.h.get("CombinedDPS") or 1)
    if ail_dps > 0.2:
        return _f(WARN, "Monsters avoid elemental ailments", "A big part of your damage comes from ailments.")
    return _f(OK, "Monsters avoid elemental ailments", "Your damage does not rely on ailments.")


def r_more_life(m, c):
    return _f(INFO, f"{m.group('pct')}% more monster life", "Fights take longer.")


RULES = [
    (re.compile(r"Monsters (?:deal|gain) (?P<pct>\d+)% (?:extra|of \w+(?: \w+)? Damage as extra) (?:\w+ )?Damage as (?P<elem>Fire|Cold|Lightning|Chaos)", re.I), r_extra_damage),
    (re.compile(r"Monsters deal (?P<pct>\d+)% extra (?:Physical )?Damage as (?P<elem>Fire|Cold|Lightning|Chaos)", re.I), r_extra_damage),
    (re.compile(r"Monsters gain (?P<pct>\d+)% of (?:Physical|Elemental) Damage as Extra (?P<elem>Fire|Cold|Lightning|Chaos) Damage", re.I), r_extra_damage),
    (re.compile(r"Monsters reflect (?P<pct>\d+)% of (?P<kind>Elemental|Physical) Damage", re.I), r_reflect),
    (re.compile(r"Players cannot regenerate Life, Mana or Energy Shield", re.I), r_no_regen),
    (re.compile(r"Players have (?P<pct>\d+)% less Recovery Rate of Life and Energy Shield", re.I), r_less_recovery),
    (re.compile(r"-(?P<pct>\d+)% (?:to )?maximum Player Resistances", re.I), r_max_res),
    (re.compile(r"(?:Players )?[Cc]annot Leech (?P<what>Life|Mana)", re.I), r_cannot_leech),
    (re.compile(r"Players are Cursed with (?P<curse>[A-Za-z ]+?)(?:,|$| \()", re.I), r_cursed),
    (re.compile(r"Monsters have \d+% increased Critical Strike Chance|\+\d+% to Monster Critical Strike Multiplier", re.I), r_crit),
    (re.compile(r"Monsters have \d+% increased (?:Attack|Cast|Attack and Cast) Speed", re.I), r_speed),
    (re.compile(r"Monsters fire (?P<n>\d+) additional Projectiles", re.I), r_projectiles),
    (re.compile(r"Area has patches of (?P<kind>burning|chilled|shocked) ground", re.I), r_ground),
    (re.compile(r"Monsters (?:Poison|Bleed|Blind|Freeze|Ignite|Shock)|Monsters have a \d+% chance to (?P<ail>Poison|Bleed|Blind|Freeze|Ignite|Shock) on Hit|Monsters (?:always |can )?(?P<ail2>Poison|Bleed|Blind) ", re.I), None),
    (re.compile(r"Players have (?P<pct>\d+)% less Area of Effect", re.I), r_less_aoe),
    (re.compile(r"Players have (?P<pct>\d+)% less (?P<what>Armour|Evasion Rating|Block Chance)", re.I), r_less_defence),
    (re.compile(r"Monsters have \d+% chance to Avoid Elemental Ailments", re.I), r_ailment_avoid),
    (re.compile(r"(?P<pct>\d+)% (?:more|increased) Monster Life", re.I), r_more_life),
]

# simple ailment wording gets its own regex because the group names differ between the variants
AILMENT_RE = re.compile(r"Monsters? (?:have a \d+% chance to |always |can )?(?P<ail>Poison|Bleed|Blind|Freeze|Ignite|Shock)", re.I)
RULES = [(rx, fn) for rx, fn in RULES if fn is not None] + [(AILMENT_RE, r_ailment)]


# property blocks ("Map Tier: 16", "Item Level: 83") and the usage description are not modifiers
SKIP_BLOCK_RE = re.compile(r"(Map Tier|Item Level|Monster Level|Item Quantity|Item Rarity|Monster Pack Size|Atlas Region|Note|Requirements):|Travel to (this|an?) ", re.I)
SKIP_LINE_RE = re.compile(r"(Corrupted|Unidentified|Mirrored|Split|Travel to .*|Can only be used .*|[\w ]+: \+?\d+%.*)$")


def parse_map(text):
    """Returns {'name', 'tier', 'mods': [...]} for the text copied from a map, or None when it is not a map."""
    if "Item Class:" not in text or "Maps" not in text.split("Item Class:", 1)[1].splitlines()[0]:
        return None
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    name = ""
    for i, l in enumerate(lines):
        if l.startswith("Rarity:") and i + 1 < len(lines):
            name = lines[i + 1]
            if i + 2 < len(lines) and "---" not in lines[i + 2]:
                name += f" ({lines[i + 2]})"
            break
    # The copied text is split into blocks by "--------". Every line of a modifier block is kept, so a modifier with
    # an unexpected wording ends up as "not rated" instead of being silently ignored.
    tier = ""
    mods = []
    blocks, current = [], []
    for l in lines:
        if set(l) == {"-"}:
            blocks.append(current)
            current = []
        else:
            current.append(l)
    blocks.append(current)
    for block in blocks[1:]:                      # block 0 is the header: class, rarity, name
        for l in block:
            if l.startswith("Map Tier:"):
                tier = l.split(":", 1)[1].strip()
        if any(SKIP_BLOCK_RE.match(l) for l in block):
            continue
        for l in block:
            if l.startswith(("{", "(")) or SKIP_LINE_RE.match(l):
                continue
            mods.append(re.sub(r"\s*\((?:implicit|crafted|fractured|enchant|augmented)\)$", "", l))
    return {"name": name, "tier": tier, "mods": mods}


def assess_map(map_info, h):
    """Returns (verdict, findings, unrated). verdict: 'DANGEROUS' | 'CAUTION' | 'SAFE'."""
    c = Ctx(h)
    findings, unrated = [], []
    for mod in map_info["mods"]:
        done = False
        for rx, fn in RULES:
            m = rx.search(mod)
            if m:
                f = fn(m, c)
                if f:
                    f["mod"] = mod
                    findings.append(f)
                done = True
                break
        if not done:
            unrated.append(mod)
    levels = {f["level"] for f in findings}
    verdict = "DANGEROUS" if BAD in levels else "CAUTION" if WARN in levels else "SAFE"
    order = {BAD: 0, WARN: 1, INFO: 2, OK: 3}
    findings.sort(key=lambda f: order[f["level"]])
    return verdict, findings, unrated
