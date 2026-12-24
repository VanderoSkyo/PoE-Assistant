"""
PoE Assistant - unofficial item-comparison HUD for Path of Exile 1.

Loads your character from the public PoE character API, calculates it with Path of Building's
own calculation engine (pob_engine.py, downloaded and kept up to date by pob_updater.py) and,
when you copy an item in game (Ctrl+C, or Ctrl+Alt+C for craft suggestions), tells you whether
it is an upgrade for your build.

Not affiliated with or endorsed by Grinding Gear Games.
Errors are written to poe_assistant.log (see the data folder shown in the settings panel).
"""
import os
import sys
import json
import shutil
import time
import queue
import threading
import traceback
import urllib.parse
import tkinter as tk

import requests
import pyperclip
import customtkinter as ctk

import build_health
import map_safety

APP_VERSION = "0.2.0"
TESTED_POB = "2.69"            # Path of Building version the app was developed against
PROJECT_URL = "https://github.com/VanderoSkyo/PoE-Assistant"
USER_AGENT = f"PoEAssistant/{APP_VERSION} (contact: {PROJECT_URL})"
GGG_NOTICE = "This product isn't affiliated with or endorsed by Grinding Gear Games in any way."


def get_data_dir():
    """Writable per-user folder for settings, log and the Path of Building data."""
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    path = os.path.join(base, "PoE Assistant")
    os.makedirs(path, exist_ok=True)
    return path


SCRIPT_DIR = os.path.dirname(os.path.abspath(sys.argv[0] if getattr(sys, "frozen", False) else __file__))
DATA_DIR = get_data_dir()
CONFIG_FILE = os.path.join(DATA_DIR, "config.json")
CACHE_FILE = os.path.join(DATA_DIR, "account_cache.json")
LOG_FILE = os.path.join(DATA_DIR, "poe_assistant.log")
CORE_DIR = os.path.join(DATA_DIR, "pob_core")

REFRESH_SECONDS = 120          # how often the character is refreshed from the server
HEADERS = {"User-Agent": USER_AGENT, "Accept": "application/json"}
EPS = 0.05                     # changes below 0.05% count as no change

# --- look: dark stone and gold, after the in-game item tooltips
BG, PANEL, LINE = "#0f0d0b", "#1a1611", "#3b3020"
TEXT, MUTED, ACCENT = "#e8dfcc", "#a89a7c", "#d9b566"
GOOD, BAD, WARN = "#7fd68a", "#ff8a7a", "#f0c25a"
FRAME, FRAME_IN = "#8a6d38", "#4a3c24"                  # outer and inner window border
BTN, BTN_HOVER, BTN_TEXT = "#2b2413", "#423719", "#f0d58a"
CARD_EDGE, CARD, HIGHLIGHT = "#b8a04a", "#17130e", "#f5ea7a"
LIFE_COLOR, ES_COLOR = "#e07b6a", "#8db8e8"
RES_COLORS = {"FIRE": "#f08a5d", "COLD": "#7fb2f0", "LIGHT": "#e8cf5a", "CHAOS": "#c792d8"}
FONT, HEAD = "Alegreya Sans", "Alegreya SC"             # bundled in the fonts folder (SIL OFL)
FONT_FILES = ("AlegreyaSans-Regular.ttf", "AlegreyaSans-Bold.ttf", "AlegreyaSC-Regular.ttf", "AlegreyaSC-Bold.ttf")


def font_dir():
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "fonts")


def load_fonts():
    """Makes the bundled fonts usable by this process only, nothing is installed in the system."""
    for name in FONT_FILES:
        path = os.path.join(font_dir(), name)
        try:
            if sys.platform.startswith("win"):
                import ctypes
                ctypes.windll.gdi32.AddFontResourceExW(path, 0x10, 0)          # FR_PRIVATE
            else:
                ctk.FontManager.load_font(path)
        except Exception:
            log(f"Could not load the font {path}:\n{traceback.format_exc()}")


def apply_theme():
    """Square corners and gold controls for every customtkinter widget."""
    ctk.set_appearance_mode("dark")
    t = ctk.ThemeManager.theme

    def style(widget, **values):
        for key, value in values.items():
            t[widget][key] = value if isinstance(value, (int, float)) or value == "transparent" else [value, value]

    style("CTk", fg_color=BG)
    style("CTkToplevel", fg_color=BG)
    style("CTkFrame", corner_radius=0, fg_color=PANEL, top_fg_color=PANEL, border_color=LINE)
    style("CTkButton", corner_radius=0, border_width=1, fg_color=BTN, hover_color=BTN_HOVER,
          border_color=FRAME_IN, text_color=BTN_TEXT, text_color_disabled=MUTED)
    style("CTkOptionMenu", corner_radius=0, fg_color=PANEL, button_color=BTN, button_hover_color=BTN_HOVER,
          text_color=TEXT)
    style("CTkSwitch", fg_color=LINE, progress_color=FRAME, button_color=BTN_TEXT, button_hover_color=HIGHLIGHT,
          text_color=TEXT)
    style("CTkEntry", corner_radius=0, border_width=1, fg_color=BG, border_color=FRAME_IN, text_color=TEXT)
    style("CTkScrollbar", corner_radius=0, button_color=LINE, button_hover_color=FRAME)
    style("CTkSegmentedButton", corner_radius=0, fg_color=BG, selected_color=BTN, selected_hover_color=BTN_HOVER,
          unselected_color=BG, unselected_hover_color=PANEL, text_color=BTN_TEXT)
    style("CTkTextbox", corner_radius=0, fg_color=BG, text_color=TEXT, scrollbar_button_color=FRAME_IN,
          scrollbar_button_hover_color=FRAME)
    style("DropdownMenu", fg_color=PANEL, hover_color=BTN_HOVER, text_color=TEXT)


def framed(window):
    """The double gold border every window has; returns the frame to build inside."""
    outer = ctk.CTkFrame(window, border_width=2, border_color=FRAME, fg_color=BG)
    outer.pack(fill="both", expand=True)
    inner = ctk.CTkFrame(outer, border_width=1, border_color=FRAME_IN, fg_color=BG)
    inner.pack(fill="both", expand=True, padx=5, pady=5)
    body = ctk.CTkFrame(inner, fg_color=BG)
    body.pack(fill="both", expand=True, padx=2, pady=2)
    return body


def close_button(parent, command):
    return ctk.CTkButton(parent, text="✕", width=30, height=30, fg_color=PANEL, hover_color="#7f1d1d",
                         font=(FONT, 14), command=command)


def title_bar(window, body, text):
    """Draggable heading with a subtitle and a close button. Returns (title, subtitle) labels."""
    bar = ctk.CTkFrame(body, fg_color=BG)
    bar.pack(fill="x", padx=8, pady=(4, 0))
    close_button(bar, window.hide).pack(side="right", anchor="n")
    col = ctk.CTkFrame(bar, fg_color=BG)
    col.pack(side="left", fill="x", expand=True)
    title = ctk.CTkLabel(col, text=text, font=(HEAD, 18, "bold"), text_color=ACCENT, anchor="w", height=24)
    title.pack(fill="x")
    subtitle = ctk.CTkLabel(col, text="", font=(FONT, 11), text_color=MUTED, anchor="w", height=14)
    subtitle.pack(fill="x")
    for w in (bar, col, title, subtitle):
        w.bind("<Button-1>", window._start_drag)
        w.bind("<B1-Motion>", window._do_drag)
    ctk.CTkFrame(body, height=1, fg_color=FRAME).pack(fill="x", padx=8, pady=(4, 6))
    return title, subtitle


def log(msg):
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    try:
        print(line)
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


# ------------------------------------------------------------------ serwer PoE
_blocked_until = 0.0              # set when the server asks us to slow down


def http_text(url):
    global _blocked_until
    wait = _blocked_until - time.time()
    if wait > 0:
        raise RuntimeError(f"The server asked to slow down. Trying again in {wait:.0f} s.")
    r = requests.get(url, headers=HEADERS, timeout=15)
    if r.status_code == 200:
        return r.text
    if r.status_code == 403:
        raise RuntimeError("Server rejected the request (403). Check that the account and characters are public.")
    if r.status_code == 429:
        try:
            _blocked_until = time.time() + float(r.headers.get("Retry-After", 60))
        except ValueError:
            _blocked_until = time.time() + 60
        raise RuntimeError("Too many requests (429). Wait a moment.")
    raise RuntimeError(f"Server returned code {r.status_code}.")


def fetch_characters(account):
    if not account:
        raise RuntimeError("Enter your PoE account name in the settings panel.")
    url = ("https://www.pathofexile.com/character-window/get-characters?accountName="
           + urllib.parse.quote(account))
    try:
        data = json.loads(http_text(url))
        if isinstance(data, list) and data:
            try:
                with open(CACHE_FILE, "w", encoding="utf-8") as f:
                    json.dump({"account_name": account, "characters": data}, f, indent=2)
            except Exception:
                pass
            return data
        raise RuntimeError("The account has no visible characters.")
    except Exception as e:
        log(f"fetch_characters: {e}")
        try:
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                cached = json.load(f)
            if cached.get("account_name") == account and cached.get("characters"):
                return cached["characters"]
        except Exception:
            pass
        raise


# ------------------------------------------------------------------ drop ze schowka
WEAPON_WORDS = ["bow", "wand", "axe", "sword", "mace", "dagger", "claw", "staff", "staves", "sceptre"]


def classify_drop(raw):
    """Zwraca slownik z opisem przedmiotu albo None, jesli to nie jest przedmiot z PoE."""
    if not raw or "Rarity:" not in raw or ("--------" not in raw and "Item Class:" not in raw):
        return None
    lines = [l.strip() for l in raw.splitlines() if l.strip()]

    item_class = ""
    for l in lines:
        if l.startswith("Item Class:"):
            item_class = l.split(":", 1)[1].strip().lower()
            break

    slots = None
    exact = {
        "helmets": ["Helmet"], "body armours": ["Body Armour"], "gloves": ["Gloves"],
        "boots": ["Boots"], "belts": ["Belt"], "amulets": ["Amulet"],
        "rings": ["Ring 1", "Ring 2"], "shields": ["Weapon 2"], "quivers": ["Weapon 2"],
    }
    if item_class in exact:
        slots = exact[item_class]
    elif item_class in ("life flasks", "mana flasks", "hybrid flasks", "utility flasks", "jewels", "abyss jewels"):
        slots = ["@AUTO"]     # the engine tries every valid slot of your build (flask slots, allocated jewel sockets)
    elif any(w in item_class for w in WEAPON_WORDS):
        slots = ["Weapon 1"]

    name = "Item"
    for i, l in enumerate(lines):
        if l.startswith("Rarity:"):
            nxt = lines[i + 1] if i + 1 < len(lines) else ""
            nxt2 = lines[i + 2] if i + 2 < len(lines) else ""
            if nxt2 and "---" not in nxt2:
                name = f"{nxt} ({nxt2})"
            elif nxt:
                name = nxt
            break

    return {"raw": raw.strip(), "slots": slots, "name": name, "item_class": item_class}


# ------------------------------------------------------------------ ocena
def pct(new, base):
    if base:
        return (new - base) / base * 100.0
    return 0.0 if not new else 100.0


def pick_best(results):
    """Wybiera najlepszy wariant (np. lepszy z dwoch pierscieni)."""
    best = None
    for r in results:
        b, n = r["base"], r["new"]
        d_dps = pct(n["dps"], b["dps"])
        d_ehp = pct(n["ehp"], b["ehp"])
        score = d_dps + d_ehp
        if best is None or score > best["score"]:
            best = {"r": r, "d_dps": d_dps, "d_ehp": d_ehp, "score": score}
    return best


STAT_LABELS = [
    ("Armour", "Armour", 0), ("Evasion", "Evasion", 0), ("es", "ES", 0), ("mana", "Mana", 0),
    ("BlockChance", "Block", 1), ("SpellBlockChance", "Spell Block", 1),
    ("SpellSuppressionChance", "Suppression", 1), ("CritChance", "Crit", 2),
    ("Str", "Str", 0), ("Dex", "Dex", 0), ("Int", "Int", 0),
]


def stat_changes(b, n):
    parts = []
    for key, label, dec in STAT_LABELS:
        d = n.get(key, 0) - b.get(key, 0)
        if round(abs(d), dec) > 0:
            parts.append(f"{label} {d:+.{dec}f}")
    return "   ".join(parts)


def evaluate(results):
    best = pick_best(results)
    r = best["r"]
    up = best["d_dps"] > EPS or best["d_ehp"] > EPS
    down = best["d_dps"] < -EPS or best["d_ehp"] < -EPS
    if up and not down:
        verdict, color, advice = "UPGRADE", GOOD, "Worth equipping."
    elif down and not up:
        verdict, color, advice = "DOWNGRADE", BAD, "Keep your current item."
    elif up and down:
        verdict, color, advice = "TRADE-OFF", WARN, "Depends: more damage or more defence."
    else:
        verdict, color, advice = "NO CHANGE", MUTED, "No difference for your build."
    where = (r.get("label") or r["slot"]) + (f"  ·  replaces: {r['equipped'][:30]}" if r.get("equipped") else "  ·  empty slot")
    return {"verdict": verdict, "color": color, "advice": advice, "best": best, "where": where,
            "stats": stat_changes(r["base"], r["new"])}


def build_notes(best, analysis):
    """Short notes: resistance cap, most valuable and weakest modifier."""
    r = best["r"]
    b, n = r["base"], r["new"]
    notes = []
    for key, label in (("fire", "fire"), ("cold", "cold"), ("light", "lightning")):
        cap = n.get(key + "_max", 75)
        if b[key] < cap <= n[key]:
            notes.append(f"Closes the {label} resistance cap.")
        elif n[key] < cap:
            notes.append(f"{cap - n[key]:.0f}% short of the {label} resistance cap.")
    dead_lines = []
    if analysis:
        full = analysis["full"]
        scored = []
        for m in analysis.get("mods", []):
            d_dps = pct(full["dps"], m["without"]["dps"])
            d_ehp = pct(full["ehp"], m["without"]["ehp"])
            scored.append((d_dps + d_ehp, d_dps, d_ehp, m))
        top = sorted([x for x in scored if x[0] > 0.3], key=lambda x: -x[0])[:1]
        for _, dd, de, m in top:
            notes.append(f"Most valuable mod: {m['line'][:50]} ({dd:+.1f}% DPS, {de:+.1f}% EHP).")
        if analysis.get("rarity") == "UNIQUE":
            notes.append("Unique: modifiers cannot be changed.")
        else:
            dead = [x for x in scored if x[3]["kind"] == "explicit" and abs(x[1]) < 0.1 and abs(x[2]) < 0.1]
            dead_lines = [x[3]["line"] for x in dead[:2]]
            if dead_lines:
                notes.append("Barely useful for your build (replace candidate): " + "; ".join(l[:40] for l in dead_lines) + ".")
    return notes, dead_lines


def rank_entries(entries, base, limit=5, min_score=0.2):
    out = []
    for e in entries:
        n = e["new"]
        d_dps, d_ehp = pct(n["dps"], base["dps"]), pct(n["ehp"], base["ehp"])
        out.append((d_dps + d_ehp, d_dps, d_ehp, e))
    out.sort(key=lambda x: -x[0])
    return [x for x in out if x[0] > min_score][:limit]


GOALS = ("Balance", "Damage", "Defence")


def upgrade_sections(data, goal="Balance"):
    """Turns the engine's upgrade data into (title, hint, cards, empty_text) sections, best cards first."""
    base = data["base"]
    level = data.get("item_level") or "?"

    def gain(card):
        d, e = card["dps"], card["ehp"]
        return d if goal == "Damage" else e if goal == "Defence" else d + e

    def distinct(found):
        """Drops repeats: the same text, or a different modifier with exactly the same effect."""
        seen, out = set(), []
        for c in found:
            keys = {c["title"], (round(c["dps"], 1), round(c["ehp"], 1))}
            if not keys & seen:
                seen |= keys
                out.append(c)
        return out

    def cards(entries, note, limit):
        out = []
        for entry in entries:
            card = {"title": entry["label"][:110], "dps": pct(entry["new"]["dps"], base["dps"]),
                    "ehp": pct(entry["new"]["ehp"], base["ehp"]),
                    "note": note(entry) if callable(note) else note}
            if gain(card) >= 0.2:
                out.append(card)
        out.sort(key=gain, reverse=True)
        return distinct(out)[:limit]

    sections = []
    now = []
    if data.get("bench"):
        replaces = data.get("bench_replaces")
        now += cards(data["bench"], lambda e: ("Replaces your current bench craft." if replaces
                     else f"Takes an open {e['side'].lower()}.") + " The recipe must be unlocked.", 3)
    if data.get("anoints"):
        now += cards([dict(e, label="Anoint " + e["label"]) for e in data["anoints"]],
                     "Anoint with oils. Replaces the current anointment.", 3)
    now.sort(key=gain, reverse=True)
    rarity = data.get("rarity")
    if data.get("locked"):
        why = "This item is corrupted or mirrored - it cannot be crafted."
    elif rarity == "UNIQUE":
        why = "Unique items cannot be crafted."
    elif rarity == "RARE" and not data.get("craftable"):
        why = "Copy the item with Ctrl+Alt+C to see crafting options."
    elif not data.get("bench"):
        why = "No bench craft can be added to this item."
    else:
        why = "No bench craft gives a clear gain."
    sections.append(("Do it now", "certain result", now, why))

    if data.get("enchants"):
        sections.append(("Enchant", "from the Labyrinth", cards(data["enchants"],
                         "The enchants you are offered are random.", 3), "No enchant gives a clear gain."))

    if data.get("craftable") and not data.get("locked"):
        rolls = []
        for side, key in (("prefix", "prefixes"), ("suffix", "suffixes")):
            rolls += cards(data.get(key, []), lambda e: f"Uses an open {side}. Best tier at item level {level} "
                                                        f"(mod level {e.get('tier_level', '?')}).", 3)
        rolls += cards(data.get("combos", []), "A pair: needs two open slots.", 2)
        for part in data.get("replace", []):
            removed = part["removed"][:60]
            rolls += cards(part.get("entries", []), f"Only instead of your weakest {part['type'].lower()}: "
                                                    f"{removed}.", 2)
        rolls.sort(key=gain, reverse=True)
        sections.append(("Worth rolling", "random result", distinct(rolls)[:6], "No random modifier gives a clear gain."))
    return sections


def mod_lines(analysis):
    """Linie do kolumny porownania: modyfikator + ile daje (DPS/EHP po jego usunieciu)."""
    if not analysis or not analysis.get("mods"):
        return [("(no modifier data)\n", "mut")]
    full = analysis["full"]
    items = []
    for m in analysis["mods"]:
        dd = pct(full["dps"], m["without"]["dps"])
        de = pct(full["ehp"], m["without"]["ehp"])
        items.append((m["kind"] != "implicit", -(dd + de), m["line"], dd, de))
    items.sort(key=lambda x: (x[0], x[1]))
    rows = []
    for _, neg, line, dd, de in items:
        score = -neg
        tag = "good" if score > 1.0 else "t" if score > 0.2 else "mut"
        rows.append((f"{line}\n", tag))
        tip = []
        if abs(dd) >= 0.05:
            tip.append(f"DPS {dd:+.1f}%")
        if abs(de) >= 0.05:
            tip.append(f"EHP {de:+.1f}%")
        rows.append(("    " + (", ".join(tip) if tip else "no effect on your build") + "\n", "mut"))
    return rows


def compare_rows(best):
    """Wiersze do wykresu slupkowego: (etykieta, wartosc, skala, tekst, kolor)."""
    r = best["r"]
    b, n = r["base"], r["new"]
    rows = []

    def pct_row(label, key):
        v = pct(n[key], b[key])
        rows.append((label, v, 25.0, f"{v:+.1f}%", delta_color(v)))

    pct_row("DPS", "dps")
    pct_row("EHP", "ehp")
    pct_row("LIFE", "life")
    if n["es"] or b["es"]:
        pct_row("ES", "es")
    for label, key in (("FIRE", "fire"), ("COLD", "cold"), ("LIGHTNING", "light"), ("CHAOS", "chaos")):
        d_cap = n[key] - b[key]
        d_tot = n.get(key + "_total", n[key]) - b.get(key + "_total", b[key])
        text = f"{d_cap:+.0f}%"
        if round(d_tot) != round(d_cap):
            text += f" ({d_tot:+.0f}%)"
        color = delta_color(d_cap, 0.5) if round(d_cap) != 0 else MUTED
        rows.append((label, d_cap, 30.0, text, color))
    return rows


def compare_table(best):
    """Wiersze tabeli: stat | aktualnie | po zmianie | zmiana (+ wartosc i skala do slupka)."""
    r = best["r"]
    b, n = r["base"], r["new"]
    rows = []

    def num(label, key, dec=0, unit="", always=False, by_pct=True):
        cur, new = b.get(key, 0), n.get(key, 0)
        d = new - cur
        if not always and round(abs(d), dec) == 0:
            return
        pc = pct(new, cur)
        change = f"{d:+,.{dec}f}{unit}"
        if by_pct and cur:
            change += f"  ({pc:+.1f}%)"
        v = pc if by_pct else d
        rows.append({"label": label, "cur": f"{cur:,.{dec}f}{unit}", "new": f"{new:,.{dec}f}{unit}",
                     "change": change, "v": v, "scale": 25.0 if by_pct else 30.0,
                     "color": delta_color(v, EPS if by_pct else 0.5)})

    num("DPS", "dps", always=True)
    num("EHP", "ehp", always=True)
    num("LIFE", "life", always=True)
    num("ES", "es")
    num("MANA", "mana")
    for label, key in (("FIRE", "fire"), ("COLD", "cold"), ("LIGHTNING", "light"), ("CHAOS", "chaos")):
        cur_c, new_c = b[key], n[key]
        cur_t, new_t = b.get(key + "_total", cur_c), n.get(key + "_total", new_c)
        d_cap, d_tot = new_c - cur_c, new_t - cur_t
        change = f"{d_cap:+.0f}"
        if round(d_tot) != round(d_cap):
            change += f" ({d_tot:+.0f})"
        rows.append({"label": label, "cur": fmt_res(cur_c, cur_t), "new": fmt_res(new_c, new_t),
                     "change": change + "%", "v": d_cap, "scale": 30.0,
                     "color": delta_color(d_cap, 0.5) if round(d_cap) != 0 else MUTED})
    num("ARMOUR", "Armour")
    num("EVASION", "Evasion")
    num("BLOCK", "BlockChance", 1, "%", by_pct=False)
    num("SPELL BLOCK", "SpellBlockChance", 1, "%", by_pct=False)
    num("SUPPRESSION", "SpellSuppressionChance", 1, "%", by_pct=False)
    num("CRIT CHANCE", "CritChance", 2, "%", by_pct=False)
    num("STR", "Str", by_pct=False)
    num("DEX", "Dex", by_pct=False)
    num("INT", "Int", by_pct=False)
    return rows


def explain(best, analysis_new, analysis_eq, new_name, eq_name):
    """Opis slowny porownania: podsumowanie, co dochodzi, co tracisz, odpornosci."""
    r = best["r"]
    b, n = r["base"], r["new"]
    rows = []

    def head(t):
        rows.append((t + "\n", "h"))

    def line(t, tag="t"):
        rows.append((t + "\n", tag))

    def tag_for(v):
        return "good" if v > EPS else "bad" if v < -EPS else "mut"

    head("SUMMARY")
    line(f"{r['slot']}:  {eq_name or 'empty slot'}  →  {new_name}", "mut")
    line(f"DPS   {b['dps']:,.0f}  →  {n['dps']:,.0f}   ({best['d_dps']:+.1f}%)", tag_for(best["d_dps"]))
    line(f"EHP   {b['ehp']:,.0f}  →  {n['ehp']:,.0f}   ({best['d_ehp']:+.1f}%)", tag_for(best["d_ehp"]))
    line(f"Life  {b['life']:,.0f}  →  {n['life']:,.0f}   ({n['life'] - b['life']:+,.0f})", tag_for(n["life"] - b["life"]))

    def contribs(analysis):
        out = []
        if analysis and analysis.get("mods"):
            full = analysis["full"]
            for m in analysis["mods"]:
                dd = pct(full["dps"], m["without"]["dps"])
                de = pct(full["ehp"], m["without"]["ehp"])
                out.append((dd + de, dd, de, m["line"], m["kind"]))
        return out

    new_c, eq_c = contribs(analysis_new), contribs(analysis_eq)
    gains = sorted([c for c in new_c if c[0] > 0.2], reverse=True)[:5]
    losses = sorted([c for c in eq_c if c[0] > 0.2], reverse=True)[:5]
    if gains:
        head("\nWHAT THE NEW ITEM BRINGS")
        for _, dd, de, text, _k in gains:
            line(f"+ {text[:62]}   (DPS {dd:+.1f}%, EHP {de:+.1f}%)", "good")
    if losses:
        head("\nWHAT YOU GIVE UP")
        for _, dd, de, text, _k in losses:
            line(f"- {text[:62]}   (DPS {dd:+.1f}%, EHP {de:+.1f}%)", "bad")
    dead_new = [c[3] for c in new_c if c[4] == "explicit" and abs(c[1]) < 0.1 and abs(c[2]) < 0.1]
    if dead_new:
        head("\nNO EFFECT ON YOUR BUILD (new item)")
        for text in dead_new[:4]:
            line(f"· {text[:70]}", "mut")

    head("\nRESISTANCES")
    for label, key in (("Fire", "fire"), ("Cold", "cold"), ("Lightning", "light"), ("Chaos", "chaos")):
        cur_c, new_c_ = b[key], n[key]
        cur_t, new_t = b.get(key + "_total", cur_c), n.get(key + "_total", new_c_)
        if key == "chaos":
            status, tag = "", tag_for(new_t - cur_t)
        else:
            cap = n.get(key + "_max", 75)
            if new_c_ >= cap:
                status, tag = f"cap kept, {new_t - cap:.0f}% over cap", "t"
            else:
                status, tag = f"{cap - new_c_:.0f}% BELOW cap", "bad"
        line(f"{label:<10} {fmt_res(cur_c, cur_t)}  →  {fmt_res(new_c_, new_t)}   {status}", tag)

    other = stat_changes(b, n)
    if other:
        head("\nOTHER CHANGES")
        line(other, "mut")
    return rows


# ------------------------------------------------------------------ praca w tle
class EngineWorker(threading.Thread):
    """Jedyny watek, ktory dotyka Path of Building (silnik Lua nie lubi wielu watkow)."""

    def __init__(self, results, skip_versions=None, skip_jit=""):
        super().__init__(daemon=True)
        self.tasks = queue.Queue()
        self.results = results
        self.skip_versions = list(skip_versions or [])
        self.skip_jit = skip_jit          # LuaJIT version at the time the versions were skipped
        self.engine = None

    def start_engine(self):
        os.chdir(CORE_DIR)
        from pob_engine import PoBEngine
        return PoBEngine(CORE_DIR, log=lambda s: log(f"[PoB] {s}"))

    def run(self):
        try:
            from pob_updater import PoBUpdater, KNOWN_GOOD
            from pob_engine import lua_engine_version
            jit = lua_engine_version()
            skip = self.skip_versions
            if skip and self.skip_jit != jit:
                # the embedded LuaJIT changed (the 'lupa' package was updated): give skipped versions another chance
                log(f"LuaJIT changed ({self.skip_jit or 'unknown'} -> {jit}); retrying skipped Path of Building versions")
                skip = []
            updater = PoBUpdater(CORE_DIR, USER_AGENT, log=lambda s: log(f"[PoB update] {s}"),
                                 progress=lambda s: self.results.put(("status", s)),
                                 skip_versions=skip)
            self.results.put(("status", "Checking Path of Building data..."))
            info = updater.ensure()
            try:
                self.engine = self.start_engine()
            except Exception:
                # The installed Path of Building version does not work with this app (it may have been
                # downloaded just now or on an earlier start). Go back to the previous copy if there is
                # one, otherwise install the version the app was tested with.
                bad = updater.local_version()
                if not bad or bad == KNOWN_GOOD:
                    raise
                log(f"Path of Building {bad} failed to start:\n" + traceback.format_exc())
                self.results.put(("bad_pob", (bad, jit)))
                restored = updater.rollback() if info.get("updated") else False
                if not restored:
                    self.results.put(("status", f"Path of Building {bad} is not supported yet - installing a tested version..."))
                    restored = updater.install_known_good()
                if not restored:
                    raise
                info = {"updated": False, "version": updater.local_version() or "previous"}
                self.engine = self.start_engine()
            self.results.put(("engine_ready", {"pob": info.get("version"), "jit": self.engine.jit_version,
                                               "caps": self.engine.caps, "mode": self.engine.mode}))
        except Exception as e:
            log("Path of Building failed to start:\n" + traceback.format_exc())
            self.results.put(("fatal", f"PoB failed to start: {str(e)[:200]}"))
            return

        while True:
            kind, payload = self.tasks.get()
            try:
                if kind == "sync":
                    self.results.put(("synced", self.do_sync(*payload)))
                elif kind == "equipment":
                    self.results.put(("equipment", self.engine.equipment()))
                elif kind == "flask":
                    self.results.put(("stats", self.engine.set_flask_active(*payload)))
                elif kind == "config":
                    self.results.put(("stats", self.engine.set_config(payload)))
                elif kind == "health":
                    self.results.put(("health", build_health.assess(self.engine.health())))
                elif kind == "weights":
                    try:
                        rows = self.engine.weights("Ring 2")
                    except Exception:
                        rows = self.engine.weights("Ring 1")
                    self.results.put(("weights", rows))
                elif kind == "map":
                    verdict, findings, unrated = map_safety.assess_map(payload, self.engine.health())
                    self.results.put(("map", {"info": payload, "verdict": verdict, "findings": findings,
                                              "unrated": unrated}))
                elif kind == "scan":
                    stats = self.engine.scan_skills()
                    info = self.engine.skills()
                    self.results.put(("scanned", {"stats": stats, "skills": info["skills"], "current": info["current"]}))
                elif kind == "select_skill":
                    self.results.put(("stats", self.engine.select_skill(*payload)))
                elif kind == "compare":
                    drop = payload
                    res = self.engine.compare_item(drop["raw"], drop["slots"])
                    self.results.put(("compared", {"drop": drop, "results": res}))
                    best = pick_best(res)
                    try:
                        analysis = self.engine.analyze_mods(drop["raw"], best["r"]["slot"])
                    except Exception:
                        log("analiza modyfikatorow nieudana:\n" + traceback.format_exc())
                        analysis = None
                    self.results.put(("tips", {"drop": drop, "best": best, "analysis": analysis}))
                elif kind == "equipped":
                    self.results.put(("equipped", {"slot": payload, "data": self.engine.analyze_equipped(payload)}))
                elif kind == "sidebar":
                    self.results.put(("sidebar", self.engine.sidebar()))
                elif kind == "upgrades":
                    drop, slot = payload
                    data = self.engine.suggest_upgrades(drop["raw"], slot)
                    self.results.put(("upgrades", {"drop": drop, "data": data}))
            except Exception as e:
                log(f"blad zadania '{kind}':\n" + traceback.format_exc())
                self.results.put(("error", (kind, str(e).splitlines()[0][:200] if str(e) else "error")))

    def do_sync(self, account, char, pinned="", settings=None):
        acc = urllib.parse.quote(account)
        name = urllib.parse.quote(char["name"])

        def url(kind):
            return (f"https://www.pathofexile.com/character-window/{kind}"
                    f"?accountName={acc}&character={name}&realm=pc")

        items_json = http_text(url("get-items"))
        passives_json = http_text(url("get-passive-skills"))
        stats = self.engine.import_character(char, items_json, passives_json, pinned)
        info = self.engine.skills()
        settings = settings or {}
        try:
            if settings.get("config"):
                stats = self.engine.set_config(settings["config"])
            for slot, active in (settings.get("flasks") or {}).items():
                stats = self.engine.set_flask_active(slot, active)
        except Exception:
            log("applying the remembered settings failed:\n" + traceback.format_exc())
        return {"char": char["name"], "stats": stats, "skills": info["skills"], "current": info["current"]}


# ------------------------------------------------------------------ HUD
def fmt_res(capped, total):
    """'75%' albo '75% (135%)' - w nawiasie pelna wartosc przed capem, gdy sie roznia."""
    text = f"{capped:.0f}%"
    if round(total) != round(capped):
        text += f" ({total:.0f}%)"
    return text


def delta_color(v, eps=EPS):
    return GOOD if v > eps else BAD if v < -eps else MUTED


GEAR_ORDER = ["Weapon 1", "Weapon 2", "Helmet", "Body Armour", "Gloves", "Boots", "Belt", "Amulet", "Ring 1", "Ring 2"]
RARITY_COLORS = {"UNIQUE": "#e07b39", "RARE": "#f2e46e", "MAGIC": "#8f9bff", "NORMAL": "#d0d0d0", "RELIC": "#60c060"}
LEVEL_COLORS = {"bad": BAD, "warn": WARN, "info": "#60a5fa", "ok": GOOD}
CONFIG_SWITCHES = [
    ("usePowerCharges", "Power charges"), ("useFrenzyCharges", "Frenzy charges"),
    ("useEnduranceCharges", "Endurance charges"), ("buffOnslaught", "Onslaught"),
    ("buffFortification", "Fortification"), ("buffArcaneSurge", "Arcane Surge"),
    ("conditionLeeching", "You are leeching"), ("conditionEnemyShocked", "Enemy is shocked"),
]
ENEMY_TYPES = ["None", "Boss", "Pinnacle", "Uber"]
PRESETS = {"Mapping (no boss)": "None", "Pinnacle boss": "Pinnacle", "Uber boss": "Uber"}


class CharacterWindow:
    """Equipment (with flask switches), Path of Building configuration, build health and stat weights."""
    W, H = 600, 700

    def __init__(self, app):
        self.app = app
        self.visible = False
        self.target_map = {}
        self.cfg_vars = {}
        self.win = ctk.CTkToplevel(app.root, fg_color=BG)
        self.win.withdraw()
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.attributes("-alpha", 0.96)
        frame = framed(self.win)
        self.title, self.subtitle = title_bar(self, frame, "Character")

        self.tabs = ctk.CTkTabview(frame, fg_color=PANEL, height=620)
        self.tabs.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self.tabs._segmented_button.configure(font=(HEAD, 14))
        t_eq, t_cfg = self.tabs.add("Equipment"), self.tabs.add("Config")
        t_health, t_w = self.tabs.add("Health"), self.tabs.add("Weights")

        # --- Equipment
        top = ctk.CTkFrame(t_eq, fg_color="transparent")
        top.pack(fill="x", pady=(0, 4))
        ctk.CTkLabel(top, text="Compare new items against:", font=(FONT, 12), text_color=MUTED).pack(side="left", padx=(4, 6))
        self.target_menu = ctk.CTkOptionMenu(top, values=["Auto (best slot)"], height=22, font=(FONT, 12), width=190,
                                             fg_color=BG, button_color=LINE,
                                             dropdown_fg_color=PANEL, command=self._on_target)
        self.target_menu.pack(side="left")
        ctk.CTkButton(top, text="Refresh", width=60, height=22, font=(FONT, 12), fg_color=BG, hover_color=LINE,
                      text_color=MUTED, command=lambda: app.refresh_character_tabs(True)).pack(side="right", padx=4)
        self.eq_frame = ctk.CTkScrollableFrame(t_eq, fg_color=BG)
        self.eq_frame.pack(fill="both", expand=True)

        # --- Config
        c = ctk.CTkFrame(t_cfg, fg_color="transparent")
        c.pack(fill="both", expand=True, padx=6, pady=4)
        ctk.CTkLabel(c, text="These are Path of Building's own configuration options. They change how DPS and EHP are "
                             "calculated, so numbers match your situation. Remembered per character.",
                     font=(FONT, 12), text_color=MUTED, wraplength=520, justify="left").pack(anchor="w", pady=(0, 8))
        row = ctk.CTkFrame(c, fg_color="transparent")
        row.pack(fill="x", pady=2)
        ctk.CTkLabel(row, text="Enemy", font=(FONT, 13, "bold"), text_color=TEXT, width=70, anchor="w").pack(side="left")
        self.enemy_menu = ctk.CTkOptionMenu(row, values=ENEMY_TYPES, height=24, font=(FONT, 13), width=150, fg_color=BG,
                                            button_color=LINE, dropdown_fg_color=PANEL,
                                            command=lambda _v: app.on_config_change())
        self.enemy_menu.set("Pinnacle")
        self.enemy_menu.pack(side="left")
        pr = ctk.CTkFrame(c, fg_color="transparent")
        pr.pack(fill="x", pady=(6, 4))
        ctk.CTkLabel(pr, text="Presets", font=(FONT, 12), text_color=MUTED, width=70, anchor="w").pack(side="left")
        for label, enemy in PRESETS.items():
            ctk.CTkButton(pr, text=label, height=24, font=(FONT, 12), fg_color=BG, hover_color=LINE, text_color=TEXT,
                          command=lambda e=enemy: self._preset(e)).pack(side="left", padx=3)
        sw = ctk.CTkFrame(c, fg_color=BG)
        sw.pack(fill="x", pady=(8, 4))
        for i, (var, label) in enumerate(CONFIG_SWITCHES):
            v = tk.BooleanVar(value=False)
            self.cfg_vars[var] = v
            ctk.CTkSwitch(sw, text=label, variable=v, font=(FONT, 13), command=app.on_config_change).grid(
                row=i // 2, column=i % 2, sticky="w", padx=16, pady=6)

        # --- Health / Weights: read-only text boxes
        self.health_box = self._text_tab(t_health)
        wtop = ctk.CTkFrame(t_w, fg_color="transparent")
        wtop.pack(fill="x", pady=(0, 4))
        ctk.CTkLabel(wtop, text="What is worth looking for on a new item - typical rolls tested on an empty ring slot.",
                     font=(FONT, 12), text_color=MUTED, wraplength=430, justify="left").pack(side="left", padx=4)
        ctk.CTkButton(wtop, text="Recalculate", width=80, height=22, font=(FONT, 12), fg_color=BG, hover_color=LINE,
                      text_color=TEXT, command=lambda: app.worker.tasks.put(("weights", None))).pack(side="right", padx=4)
        self.weights_box = self._text_tab(t_w)

    # ---- helpers
    def _text_tab(self, parent):
        box = ctk.CTkTextbox(parent, font=(FONT, 13), fg_color=BG, text_color=TEXT, wrap="word", border_width=0)
        box.pack(fill="both", expand=True)
        for tag, color in (("t", TEXT), ("h", ACCENT), ("mut", MUTED), ("good", GOOD), ("bad", BAD), ("warn", WARN),
                           ("info", LEVEL_COLORS["info"]), ("ok", GOOD)):
            box.tag_config(tag, foreground=color)
        box.configure(state="disabled")
        return box

    @staticmethod
    def _write(box, rows):
        box.configure(state="normal")
        box.delete("1.0", "end")
        for text, tag in rows:
            box.insert("end", text, tag)
        box.configure(state="disabled")

    def _start_drag(self, e):
        self._dx, self._dy = e.x, e.y

    def _do_drag(self, e):
        self.win.geometry(f"+{self.win.winfo_x() + e.x - self._dx}+{self.win.winfo_y() + e.y - self._dy}")

    def show(self, tab=None):
        if tab:
            self.tabs.set(tab)
        if not self.visible:
            root = self.app.root
            x = root.winfo_x() - self.W - 6
            if x < 0:
                x = max(10, root.winfo_x() + root.winfo_width() + 6)
            self.win.geometry(f"{self.W}x{self.H}+{x}+{root.winfo_y() + 30}")
            self.win.deiconify()
            self.visible = True
        self.win.lift()

    def hide(self):
        self.win.withdraw()
        self.visible = False

    # ---- config tab
    def get_config_values(self):
        values = {"enemyIsBoss": self.enemy_menu.get()}
        for var, v in self.cfg_vars.items():
            values[var] = bool(v.get())
        return values

    def load_config_controls(self, settings):
        cfg = (settings or {}).get("config") or {}
        self.enemy_menu.set(cfg.get("enemyIsBoss", "Pinnacle"))
        for var, v in self.cfg_vars.items():
            v.set(bool(cfg.get(var, False)))

    def _preset(self, enemy):
        self.enemy_menu.set(enemy)
        self.app.on_config_change()

    # ---- equipment tab
    def _on_target(self, choice):
        self.app.compare_target = self.target_map.get(choice)

    def set_equipment(self, slots):
        for w in self.eq_frame.winfo_children():
            w.destroy()
        by = {s["slot"]: s for s in slots}
        gear = [by[n] for n in GEAR_ORDER if n in by]
        flasks = [s for s in slots if s["slot"].startswith("Flask") and s.get("name")]
        jewels = [s for s in slots if s.get("name") and (s["slot"].startswith("Jewel") or "Abyssal" in s["slot"])]
        scored = sorted([s for s in gear if s.get("name")], key=lambda s: s.get("dps_pct", 0) + s.get("ehp_pct", 0))
        weakest = {s["slot"] for s in scored[:2]}

        # compare-target menu
        self.target_map = {"Auto (best slot)": None}
        for s in gear + flasks:
            self.target_map[f"{s['label']}" + (f" - {s['name'][:22]}" if s.get("name") else "")] = s["slot"]
        current = next((k for k, v in self.target_map.items() if v == self.app.compare_target), "Auto (best slot)")
        self.target_menu.configure(values=list(self.target_map))
        self.target_menu.set(current)

        self._section("GEAR  -  contribution = how much the build loses without the item")
        for s in gear:
            self._row(s, s["slot"] in weakest)
        if flasks:
            self._section("FLASKS  -  switch them on or off to see what they give you")
            for s in flasks:
                self._row(s, False)
        if jewels:
            self._section("JEWELS")
            for s in jewels:
                self._row(s, False)

    def _section(self, text):
        ctk.CTkLabel(self.eq_frame, text=text, font=(FONT, 11, "bold"), text_color=MUTED, anchor="w").pack(
            fill="x", padx=4, pady=(8, 2))

    def _row(self, s, weak):
        row = ctk.CTkFrame(self.eq_frame, fg_color=PANEL)
        row.pack(fill="x", padx=2, pady=2)
        ctk.CTkLabel(row, text=s["label"], width=86, anchor="w", font=(FONT, 12), text_color=MUTED).pack(
            side="left", padx=(8, 2), pady=5)
        has = bool(s.get("name"))
        color = RARITY_COLORS.get(s.get("rarity"), TEXT) if has else MUTED
        ctk.CTkLabel(row, text=(s["name"][:30] if has else "(empty)"), anchor="w", font=(FONT, 13, "bold"),
                     text_color=color).pack(side="left", padx=4)
        if "active" in s and has:
            var = tk.BooleanVar(value=bool(s["active"]))
            ctk.CTkSwitch(row, text="", width=42, variable=var,
                          command=lambda slot=s["slot"], v=var: self.app.on_flask_toggle(slot, v.get())).pack(
                side="right", padx=(4, 8))
        if has and "dps_pct" in s:
            dps = round(s.get("dps_pct", 0), 1) + 0.0      # + 0.0 turns -0.0 into 0.0
            ehp = round(s.get("ehp_pct", 0), 1) + 0.0
            text = f"DPS {dps:+.1f}%   EHP {ehp:+.1f}%" + ("   ← weakest" if weak else "")
            ctk.CTkLabel(row, text=text, font=(FONT, 12), text_color=WARN if weak else MUTED).pack(side="right", padx=6)

    # ---- health / weights tabs
    def set_health(self, findings):
        rows = []
        for f in findings:
            rows.append(("● ", f["level"]))
            rows.append((f["title"] + "\n", "t"))
            if f.get("detail"):
                rows.append(("    " + f["detail"] + "\n", "mut"))
        if not rows:
            rows = [("No data yet.\n", "mut")]
        self._write(self.health_box, rows)

    def set_weights(self, items):
        ranked = sorted(items, key=lambda r: -(r["dps_pct"] + r["ehp_pct"]))
        rows = [("Best value for your build (one typical roll each):\n\n", "h")]
        for r in ranked[:14]:
            if r["dps_pct"] + r["ehp_pct"] < 0.05:
                continue
            rows.append((f"{r['line']}\n", "t"))
            rows.append((f"    DPS {r['dps_pct']:+.2f}%   EHP {r['ehp_pct']:+.2f}%\n", "good"))
        useless = [r["line"] for r in ranked if abs(r["dps_pct"]) + abs(r["ehp_pct"]) < 0.05]
        if useless:
            rows.append(("\nNo effect on this build right now:\n", "h"))
            rows.append(("; ".join(useless[:12]) + "\n", "mut"))
        self._write(self.weights_box, rows)


class MapWindow:
    """Pops up when a map is copied and says how risky it is for this build."""
    W, H = 560, 660

    def __init__(self, app):
        self.app = app
        self.visible = False
        self.win = ctk.CTkToplevel(app.root, fg_color=BG)
        self.win.withdraw()
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.attributes("-alpha", 0.96)
        frame = framed(self.win)
        self.title, self.subtitle = title_bar(self, frame, "Map check")
        ctk.CTkButton(frame, text="Close", height=34, font=(HEAD, 14), command=self.hide).pack(
            side="bottom", fill="x", padx=8, pady=(4, 6))
        self.map_frame = ctk.CTkScrollableFrame(frame, fg_color=BG)
        self.map_frame.pack(fill="both", expand=True, padx=4, pady=(0, 2))

    def _start_drag(self, e):
        self._dx, self._dy = e.x, e.y

    def _do_drag(self, e):
        self.win.geometry(f"+{self.win.winfo_x() + e.x - self._dx}+{self.win.winfo_y() + e.y - self._dy}")

    def show(self):
        if not self.visible:
            root = self.app.root
            x = root.winfo_x() - self.W - 6
            if x < 0:
                x = max(10, root.winfo_x() + root.winfo_width() + 6)
            self.win.geometry(f"{self.W}x{self.H}+{x}+{root.winfo_y()}")
            self.win.deiconify()
            self.visible = True
        self.win.lift()

    def hide(self):
        self.win.withdraw()
        self.visible = False

    @staticmethod
    def _map_text(parent, text, size, color, bold=False, pady=0, padx=10, font=FONT):
        label = ctk.CTkLabel(parent, text=text, font=(font, size, "bold" if bold else "normal"), text_color=color,
                             anchor="w", justify="left", wraplength=480, height=size + 8)
        label.pack(fill="x", padx=padx, pady=pady)
        return label

    def _map_card(self, color):
        """A card with a coloured stripe on the left; returns the frame to put the text in."""
        card = ctk.CTkFrame(self.map_frame, fg_color=PANEL, border_width=1, border_color=LINE)
        card.pack(fill="x", padx=2, pady=3)
        ctk.CTkFrame(card, width=4, height=10, fg_color=color).pack(side="left", fill="y", padx=(1, 0), pady=1)
        body = ctk.CTkFrame(card, fg_color=PANEL)
        body.pack(side="left", fill="x", expand=True, padx=(0, 2), pady=5)
        return body

    def set_map(self, data):
        info, verdict, findings, unrated = data["info"], data["verdict"], data["findings"], data["unrated"]
        for w in self.map_frame.winfo_children():
            w.destroy()
        bad = [f for f in findings if f["level"] == "bad"]
        warn = [f for f in findings if f["level"] == "warn"]
        fine = [f for f in findings if f["level"] in ("info", "ok")]
        self.title.configure(text=(info["name"] or "Map")[:40])
        self.subtitle.configure(text=f"Tier {info['tier'] or '?'}  ·  map check")

        # --- verdict banner
        color, back, headline, hint = {
            "DANGEROUS": (BAD, "#3a1712", "Dangerous", "think twice"),
            "CAUTION": (WARN, "#362a10", "Caution", "playable, watch out"),
            "SAFE": (GOOD, "#14301a", "Safe", "no risks found")}[verdict]
        if verdict == "SAFE" and unrated:
            headline, hint = "No known risks", "check the unrated mods"
        counts = [f"{len(bad)} dangerous", f"{len(warn)} to watch", f"{len(fine)} no problem"]
        if unrated:
            counts.append(f"{len(unrated)} not rated")
        banner = ctk.CTkFrame(self.map_frame, fg_color=back, border_width=1, border_color=color)
        banner.pack(fill="x", padx=2, pady=(2, 6))
        ctk.CTkLabel(banner, text=f"◆  {headline}  ◆", font=(HEAD, 24, "bold"), text_color=color).pack(pady=(6, 0))
        ctk.CTkLabel(banner, text=hint + "   ·   " + "   ·   ".join(counts), font=(FONT, 12), text_color=TEXT,
                     wraplength=480, height=18).pack(pady=(0, 6))

        # --- one card per risk
        for group, stripe in ((bad, BAD), (warn, WARN)):
            for f in group:
                body = self._map_card(stripe)
                self._map_text(body, f["title"], 15, stripe, True)
                if f["detail"]:
                    self._map_text(body, f["detail"], 13, TEXT)
                self._map_text(body, f"Map mod: {f['mod']}", 11, MUTED)

        # --- things that do not matter: one short line each
        if fine:
            self._map_text(self.map_frame, "No problem for your build", 14, GOOD, True, pady=(10, 0), font=HEAD)
            body = self._map_card(GOOD)
            for f in fine:
                self._map_text(body, f["title"], 13, TEXT, True)
                if f["detail"]:
                    self._map_text(body, f["detail"], 12, MUTED, pady=(0, 3))
        if unrated:
            self._map_text(self.map_frame, "Not rated - read these yourself", 14, WARN, True, pady=(10, 0), font=HEAD)
            body = self._map_card(FRAME_IN)
            for mod in unrated:
                self._map_text(body, mod, 13, TEXT)
        try:
            self.map_frame._parent_canvas.yview_moveto(0)      # a new map starts at the top
        except Exception:
            pass


class UpgradeWindow:
    """How to improve the copied item: what can be done for certain and what has to be rolled."""
    W, H = 480, 760

    def __init__(self, app):
        self.app = app
        self.visible = False
        self.data = None
        self.goal = "Balance"
        self.win = ctk.CTkToplevel(app.root, fg_color=BG)
        self.win.withdraw()
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.attributes("-alpha", 0.96)
        frame = framed(self.win)
        self.title, self.subtitle = title_bar(self, frame, "How to improve")
        row = ctk.CTkFrame(frame, fg_color=BG)
        row.pack(fill="x", padx=8, pady=(0, 4))
        self.tabs = {}
        for col, goal in enumerate(GOALS):
            row.grid_columnconfigure(col, weight=1, uniform="g")
            button = ctk.CTkButton(row, text=goal, height=34, font=(HEAD, 14), command=lambda g=goal: self.pick(g))
            button.grid(row=0, column=col, sticky="ew", padx=(0 if col == 0 else 6, 0))
            self.tabs[goal] = button
        self.list = ctk.CTkScrollableFrame(frame, fg_color=BG)
        self.list.pack(fill="both", expand=True, padx=4, pady=(0, 4))

    def _start_drag(self, e):
        self._dx, self._dy = e.x, e.y

    def _do_drag(self, e):
        self.win.geometry(f"+{self.win.winfo_x() + e.x - self._dx}+{self.win.winfo_y() + e.y - self._dy}")

    def show(self):
        if not self.visible:
            root = self.app.root
            x = root.winfo_x() - self.W - 6
            if x < 0:
                x = max(10, root.winfo_x() + root.winfo_width() + 6)
            self.win.geometry(f"{self.W}x{self.H}+{x}+{root.winfo_y()}")
            self.win.deiconify()
            self.visible = True
        self.win.lift()

    def hide(self):
        self.win.withdraw()
        self.visible = False

    def _text(self, parent, text, size=13, color=TEXT, bold=False, pady=0):
        ctk.CTkLabel(parent, text=text, font=(FONT, size, "bold" if bold else "normal"), text_color=color,
                     anchor="w", justify="left", wraplength=400, height=size + 6).pack(fill="x", padx=8, pady=pady)

    def _clear(self):
        for w in self.list.winfo_children():
            w.destroy()
        try:
            self.list._parent_canvas.yview_moveto(0)
        except Exception:
            pass

    def _style_tabs(self):
        for goal, button in self.tabs.items():
            on = goal == self.goal
            button.configure(fg_color=BTN if on else BG, text_color=BTN_TEXT if on else MUTED,
                             border_color=FRAME if on else LINE)

    def waiting(self, name):
        self.data = None
        self.subtitle.configure(text=name[:60])
        self._style_tabs()
        self._clear()
        self._text(self.list, "Checking the options... this can take up to 30 seconds.", color=MUTED, pady=12)
        self.show()

    def set_data(self, name, data):
        self.data = data
        parts = [name[:34], f"item level {data.get('item_level') or '?'}"]
        if data.get("craftable") and not data.get("locked"):
            parts.append(f"open: {data.get('open_prefix', 0)} prefix, {data.get('open_suffix', 0)} suffix")
        self.subtitle.configure(text="  ·  ".join(parts))
        self.draw()

    def pick(self, goal):
        self.goal = goal
        self._style_tabs()
        if self.data:
            self.draw()

    def draw(self):
        self._style_tabs()
        self._clear()
        sections = upgrade_sections(self.data, self.goal)
        top = max([abs(c[k]) for s in sections for c in s[2] for k in ("dps", "ehp")] + [1.0])
        for title, hint, cards, empty in sections:
            head = ctk.CTkFrame(self.list, fg_color=BG)
            head.pack(fill="x", padx=2, pady=(8, 2))
            ctk.CTkLabel(head, text=title, font=(HEAD, 17, "bold"), text_color=ACCENT, height=22).pack(side="left")
            ctk.CTkLabel(head, text=hint, font=(FONT, 12), text_color=MUTED, height=18).pack(side="right")
            ctk.CTkFrame(self.list, height=1, fg_color=FRAME_IN).pack(fill="x", padx=2, pady=(0, 2))
            if not cards:
                self._text(self.list, empty, color=MUTED, pady=4)
            for i, card in enumerate(cards):
                self._card(card, GOOD if title == "Do it now" else WARN, i == 0, top)
        errors = [self.data[k] for k in ("bench_error", "craft_error", "enchant_error", "anoint_error")
                  if self.data.get(k)]
        if errors:
            log("Upgrade ideas:\n" + "\n".join(errors))
            self._text(self.list, "Some options could not be checked - details are in the log file.", color=WARN,
                       pady=(8, 0))
        if self.data.get("partial"):
            self._text(self.list, "Stopped after about 30 s - the list may be incomplete.", color=MUTED, pady=(8, 0))

    def _card(self, card, color, best, top):
        frame = ctk.CTkFrame(self.list, fg_color=PANEL, border_width=1, border_color=LINE)
        frame.pack(fill="x", padx=2, pady=3)
        ctk.CTkFrame(frame, width=4, height=10, fg_color=color).pack(side="left", fill="y", padx=(1, 0), pady=1)
        body = ctk.CTkFrame(frame, fg_color=PANEL)
        body.pack(side="left", fill="x", expand=True, padx=(0, 2), pady=5)
        if best:
            ctk.CTkLabel(body, text="◆ best", font=(HEAD, 12), text_color=color, height=14, anchor="e").pack(
                fill="x", padx=8)
        self._text(body, card["title"], 15, bold=True)
        for label, value in (("DPS", card["dps"]), ("EHP", card["ehp"])):
            row = ctk.CTkFrame(body, fg_color=PANEL)
            row.pack(fill="x", padx=8)
            zero = abs(value) < 0.05
            tone = MUTED if zero else GOOD if value > 0 else BAD
            ctk.CTkLabel(row, text=label, font=(FONT, 12), text_color=MUTED, width=34, anchor="w", height=16).pack(
                side="left")
            ctk.CTkLabel(row, text="—" if zero else f"{value:+.1f}%", font=(FONT, 13, "bold"), text_color=tone,
                         width=62, anchor="e", height=16).pack(side="right")
            bar = ctk.CTkProgressBar(row, height=6, corner_radius=0, border_width=0, fg_color=LINE,
                                     progress_color=LINE if zero else tone)
            bar.set(0 if zero else min(abs(value) / top, 1.0))
            bar.pack(side="left", fill="x", expand=True, padx=8)
        self._text(body, card["note"], 12, MUTED)


class CompareWindow:
    """Szczegolowa analiza przedmiotu: zakladka Overview (tabela + opis) i Modifiers (obok siebie)."""
    W, H = 800, 740

    def __init__(self, app):
        self.app = app
        self.visible = False
        self.win = ctk.CTkToplevel(app.root, fg_color=BG)
        self.win.withdraw()
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.attributes("-alpha", 0.96)
        frame = framed(self.win)
        self.title, self.subtitle = title_bar(self, frame, "Item analysis")

        vrow = ctk.CTkFrame(frame, fg_color="transparent")
        vrow.pack(fill="x", padx=12, pady=(2, 4))
        self.badge = ctk.CTkLabel(vrow, text="", font=(FONT, 12, "bold"), text_color=BG,
                                  fg_color=MUTED, corner_radius=0)
        self.badge.pack(side="left")
        self.advice = ctk.CTkLabel(vrow, text="", font=(FONT, 13), text_color=MUTED)
        self.advice.pack(side="left", padx=10)

        self.tabs = ctk.CTkTabview(frame, fg_color=PANEL, height=600)
        self.tabs.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self.tabs._segmented_button.configure(font=(HEAD, 14))
        t1 = self.tabs.add("Overview")
        t2 = self.tabs.add("Modifiers")

        # --- Overview: tabela ze slupkami + opis slowny
        self.canvas = tk.Canvas(t1, width=740, height=300, bg=PANEL, highlightthickness=0)
        self.canvas.pack(padx=4, pady=(2, 4))
        self.text = ctk.CTkTextbox(t1, font=(FONT, 13), fg_color=BG, text_color=TEXT, wrap="word",
                                   border_width=0, height=230)
        self.text.pack(fill="both", expand=True, padx=4, pady=(0, 4))
        for tag, color in (("h", ACCENT), ("t", TEXT), ("good", GOOD), ("bad", BAD), ("mut", MUTED)):
            self.text.tag_config(tag, foreground=color)

        # --- Modifiers: dwie kolumny
        self.boxes, self.names = [], []
        cols = ctk.CTkFrame(t2, fg_color="transparent")
        cols.pack(fill="both", expand=True)
        for header in ("EQUIPPED", "NEW"):
            col = ctk.CTkFrame(cols, fg_color=BG)
            col.pack(side="left", fill="both", expand=True, padx=4, pady=4)
            ctk.CTkLabel(col, text=header, font=(FONT, 11), text_color=MUTED).pack(anchor="w", padx=10, pady=(6, 0))
            name = ctk.CTkLabel(col, text="", font=(FONT, 12, "bold"), text_color=ACCENT, anchor="w",
                                wraplength=330, justify="left")
            name.pack(fill="x", padx=10)
            box = ctk.CTkTextbox(col, font=(FONT, 13), fg_color=BG, text_color=TEXT, wrap="word", border_width=0)
            box.pack(fill="both", expand=True, padx=6, pady=(2, 6))
            for tag, color in (("good", GOOD), ("t", TEXT), ("mut", MUTED)):
                box.tag_config(tag, foreground=color)
            self.boxes.append(box)
            self.names.append(name)

    def _start_drag(self, e):
        self._dx, self._dy = e.x, e.y

    def _do_drag(self, e):
        self.win.geometry(f"+{self.win.winfo_x() + e.x - self._dx}+{self.win.winfo_y() + e.y - self._dy}")

    def hide(self):
        self.win.withdraw()
        self.visible = False

    def _fill(self, box, rows):
        box.configure(state="normal")
        box.delete("1.0", "end")
        for text, tag in rows:
            box.insert("end", text, tag)
        box.configure(state="disabled")

    def draw_table(self, rows):
        c = self.canvas
        c.delete("all")
        row_h = 24
        height = 30 + row_h * len(rows)
        c.configure(height=height)
        xl, xc, xn, xch = 10, 175, 300, 315          # etykieta, "aktualnie" (prawa kraw.), "po zmianie" (prawa), zmiana
        bar_mid, half = 600, 125
        for x, text, anchor in ((xl, "STAT", "w"), (xc, "CURRENT", "e"), (xn, "NEW", "e"), (xch, "CHANGE", "w")):
            c.create_text(x, 12, text=text, anchor=anchor, fill=MUTED, font=(FONT, 10, "bold"))
        c.create_line(8, 22, 735, 22, fill=LINE)
        c.create_line(bar_mid, 24, bar_mid, height - 2, fill=LINE)
        for i, row in enumerate(rows):
            y = 36 + row_h * i
            c.create_text(xl, y, text=row["label"], anchor="w", fill=MUTED, font=(FONT, 11, "bold"))
            c.create_text(xc, y, text=row["cur"], anchor="e", fill=TEXT, font=(FONT, 12))
            c.create_text(xn, y, text=row["new"], anchor="e", fill=TEXT, font=(FONT, 12, "bold"))
            c.create_text(xch, y, text=row["change"], anchor="w", fill=row["color"], font=(FONT, 12, "bold"))
            length = int(min(abs(row["v"]) / row["scale"], 1.0) * half)
            if length > 0:
                xa, xb = (bar_mid, bar_mid + length) if row["v"] > 0 else (bar_mid - length, bar_mid)
                c.create_rectangle(xa, y - 6, xb, y + 6, fill=row["color"], outline="")

    def show_data(self, drop, ev, analysis_new, equipped, slot):
        equipped = equipped or {}
        eq_name = "(loading...)" if not equipped else (None if equipped.get("empty") else equipped.get("name"))
        self.badge.configure(text=f"  {ev['verdict']}  ", fg_color=ev["color"])
        self.advice.configure(text=ev["advice"])
        self.subtitle.configure(text=f"Compared with: {slot}")

        self.draw_table(compare_table(ev["best"]))
        self._fill(self.text, explain(ev["best"], analysis_new, (equipped or {}).get("analysis"),
                                      drop["name"][:60], eq_name))

        if equipped.get("empty"):
            self.names[0].configure(text="(empty slot)")
            self._fill(self.boxes[0], [("Nothing equipped in this slot.\n", "mut")])
        else:
            self.names[0].configure(text=equipped.get("name", "(loading...)"))
            self._fill(self.boxes[0], mod_lines(equipped.get("analysis")) if equipped
                       else [("Loading...\n", "mut")])
        self.names[1].configure(text=drop["name"][:60])
        self._fill(self.boxes[1], mod_lines(analysis_new) if analysis_new else [("Analysing modifiers...\n", "mut")])

        root = self.app.root
        x = root.winfo_x() - self.W - 6
        if x < 0:
            x = max(10, root.winfo_x() + root.winfo_width() + 6)
        self.win.geometry(f"{self.W}x{self.H}+{x}+{root.winfo_y()}")
        if not self.visible:
            self.win.deiconify()
            self.win.lift()
            self.visible = True


class StatsWindow:
    """Osobne, przeciagalne okienko z pelna lista statystyk z Path of Building."""
    W, H = 390, 560

    def __init__(self, app):
        self.app = app
        self.visible = False
        self.win = ctk.CTkToplevel(app.root, fg_color=BG)
        self.win.withdraw()
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.attributes("-alpha", 0.94)
        frame = framed(self.win)
        self.title, self.subtitle = title_bar(self, frame, "PoB stats")
        self.box = ctk.CTkTextbox(frame, font=("Consolas", 11), fg_color=BG, text_color=TEXT, wrap="none",
                                  border_width=0)
        self.box.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self.box.tag_config("lab", foreground=MUTED)
        self.box.tag_config("val", foreground=TEXT)
        self.box.configure(state="disabled")

    def _start_drag(self, e):
        self._dx, self._dy = e.x, e.y

    def _do_drag(self, e):
        self.win.geometry(f"+{self.win.winfo_x() + e.x - self._dx}+{self.win.winfo_y() + e.y - self._dy}")

    def show(self):
        root = self.app.root
        x = root.winfo_x() - self.W - 6
        if x < 0:
            x = root.winfo_x() + root.winfo_width() + 6
        self.win.geometry(f"{self.W}x{self.H}+{x}+{root.winfo_y()}")
        self.win.deiconify()
        self.win.lift()
        self.visible = True

    def hide(self):
        self.win.withdraw()
        self.visible = False

    def set_lines(self, lines, subtitle=""):
        self.subtitle.configure(text=subtitle)
        self.box.configure(state="normal")
        self.box.delete("1.0", "end")
        for ln in lines:
            if ln.get("sep"):
                self.box.insert("end", "\n")
            else:
                self.box.insert("end", f"{str(ln.get('label', ''))[:30]:<30}", "lab")
                self.box.insert("end", f"{str(ln.get('value', '')):>14}\n", "val")
        self.box.configure(state="disabled")


def clipboard_sequence():
    """Windows counts every copy, even of identical text. Returns 0 where that counter does not exist."""
    try:
        import ctypes
        return ctypes.windll.user32.GetClipboardSequenceNumber()
    except Exception:
        return 0


class App:
    def __init__(self):
        load_fonts()
        apply_theme()
        self.root = ctk.CTk(fg_color=BG)
        self.root.title("PoE Assistant")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)

        self.cfg = self.load_config()
        self.root.attributes("-alpha", self.cfg.get("opacity", 0.94))
        self.account = self.cfg.get("account_name", "")

        self.chars = []
        self.current_char = None
        self.skill_map = {}
        self.skill_names = {}
        self.engine_info = {}
        self.syncing = False
        self.engine_ready = False
        self.settings_open = False
        self.eval_open = False
        self.eval_mode = "detail"
        self.last_clip = ""
        self.current_drop = None
        self.best_slot = None
        self.dead_lines = []
        self.last_results = None
        self.last_analysis = None
        self.equipped_cache = {}
        self.compare_pending = False
        self.results = queue.Queue()
        self.worker = EngineWorker(self.results, self.cfg.get("skip_pob_versions", []), self.cfg.get("skip_pob_lua", ""))

        x = self.cfg.get("pos_x", self.root.winfo_screenwidth() - 490)
        y = self.cfg.get("pos_y", 40)
        self.root.geometry(f"+{x}+{y}")

        self.build_ui()
        self.stats_win = StatsWindow(self)
        self.compare_win = CompareWindow(self)
        self.char_win = CharacterWindow(self)
        self.map_win = MapWindow(self)
        self.upg_win = UpgradeWindow(self)
        self.clip_seq = None
        self.compare_target = None
        self.resize()
        self.worker.start()
        self.set_status("Loading Path of Building and character list...", MUTED)
        if self.account:
            threading.Thread(target=self.load_characters, daemon=True).start()
        else:
            self.root.after(400, self.prompt_account)

        self.root.after(100, self.process_results)
        self.root.after(300, self.poll_clipboard)
        self.root.after(REFRESH_SECONDS * 1000, self.auto_refresh)

    # --- konfiguracja
    def load_config(self):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}

    def save_config(self):
        try:
            self.cfg["pos_x"] = self.root.winfo_x()
            self.cfg["pos_y"] = self.root.winfo_y()
            self.cfg["active_character"] = self.current_char
            self.cfg["account_name"] = self.account
            with open(CONFIG_FILE, "w", encoding="utf-8") as f:
                json.dump(self.cfg, f, indent=4)
        except Exception:
            pass

    # --- male pomocnicze do budowy interfejsu
    def label(self, parent, text="", size=11, bold=False, color=TEXT, font_name=FONT, **kw):
        return ctk.CTkLabel(parent, text=text, font=(font_name, size, "bold" if bold else "normal"),
                            text_color=color, **kw)

    def separator(self, parent):
        ctk.CTkFrame(parent, height=1, fg_color=FRAME_IN).pack(fill="x", padx=12, pady=5)

    def box(self, parent, col, **kw):
        """A bordered box in a row of equally wide columns."""
        f = ctk.CTkFrame(parent, fg_color=PANEL, border_width=1, border_color=LINE, **kw)
        f.grid(row=0, column=col, sticky="nsew", padx=(0 if col == 0 else 6, 0))
        parent.grid_columnconfigure(col, weight=1, uniform="c")
        return f

    def stat_box(self, parent, col, title, value_size=22):
        f = self.box(parent, col)
        ctk.CTkLabel(f, text=title, font=(HEAD, 12), text_color=MUTED, height=16).pack(padx=4, pady=(5, 0))
        v = ctk.CTkLabel(f, text="—", font=(FONT, value_size, "bold"), text_color=TEXT, height=value_size + 8)
        v.pack(padx=4, pady=(0, 4))
        return v

    def res_box(self, parent, col, title, color):
        f = self.box(parent, col)
        ctk.CTkFrame(f, height=3, fg_color=color).pack(fill="x", padx=1, pady=(1, 0))
        ctk.CTkLabel(f, text=title, font=(FONT, 11), text_color=MUTED, height=14).pack(padx=2, pady=(2, 0))
        v = ctk.CTkLabel(f, text="—", font=(FONT, 17, "bold"), text_color=color, height=22)
        v.pack(padx=2)
        total = ctk.CTkLabel(f, text=" ", font=(FONT, 11), text_color=MUTED, height=14)
        total.pack(padx=2, pady=(0, 4))
        return v, total

    # --- interfejs
    def build_ui(self):
        self.main_frame = framed(self.root)
        self.outer_frame = self.main_frame.master.master

        # pasek gorny
        top = ctk.CTkFrame(self.main_frame, fg_color=BG)
        top.pack(fill="x", padx=8, pady=(4, 0))
        grip = self.label(top, "◆", 12, color=FRAME, width=18)
        grip.pack(side="left", padx=(0, 4))
        for w in (grip, top):
            w.bind("<Button-1>", self.start_drag)
            w.bind("<B1-Motion>", self.do_drag)
            w.bind("<ButtonRelease-1>", lambda e: self.save_config())
        self.char_menu = ctk.CTkOptionMenu(
            top, values=["(loading)"], command=self.on_switch_character, width=270, height=30,
            font=(HEAD, 17, "bold"), fg_color=BG, button_color=BG, text_color=ACCENT)
        self.char_menu.pack(side="left")
        close_button(top, self.close).pack(side="right")
        for text, cmd in (("≡", self.toggle_settings), ("↻", self.start_sync)):
            ctk.CTkButton(top, text=text, width=30, height=30, fg_color=PANEL, font=(FONT, 15),
                          command=cmd).pack(side="right", padx=(0, 4))
        ctk.CTkFrame(self.main_frame, height=1, fg_color=FRAME).pack(fill="x", padx=8, pady=(4, 6))

        # statystyki
        stats = ctk.CTkFrame(self.main_frame, fg_color=BG)
        stats.pack(fill="x", padx=8)
        row1 = ctk.CTkFrame(stats, fg_color=BG)
        row1.pack(fill="x")
        self.v_dps = self.stat_box(row1, 0, "Damage per second")
        self.v_ehp = self.stat_box(row1, 1, "Effective hit pool")
        row2 = ctk.CTkFrame(stats, fg_color=PANEL, border_width=1, border_color=LINE)
        row2.pack(fill="x", pady=(6, 0))
        self.v_life = self.label(row2, "Life —", 14, True, LIFE_COLOR)
        self.v_life.pack(side="left", padx=14, pady=3)
        self.v_es = self.label(row2, "Energy Shield —", 14, True, ES_COLOR)
        self.v_es.pack(side="right", padx=14, pady=3)
        row3 = ctk.CTkFrame(stats, fg_color=BG)
        row3.pack(fill="x", pady=(6, 0))
        self.v_fire = self.res_box(row3, 0, "Fire", RES_COLORS["FIRE"])
        self.v_cold = self.res_box(row3, 1, "Cold", RES_COLORS["COLD"])
        self.v_light = self.res_box(row3, 2, "Lightning", RES_COLORS["LIGHT"])
        self.v_chaos = self.res_box(row3, 3, "Chaos", RES_COLORS["CHAOS"])

        skill_row = ctk.CTkFrame(self.main_frame, fg_color=BG)
        skill_row.pack(fill="x", padx=8, pady=(6, 0))
        self.label(skill_row, "Skill", 13, color=MUTED, font_name=HEAD).pack(side="left", padx=(0, 8))
        self.skill_menu = ctk.CTkOptionMenu(
            skill_row, values=["(none)"], command=self.on_skill_change, height=26, font=(FONT, 12))
        self.skill_menu.pack(side="left", fill="x", expand=True)
        ctk.CTkButton(skill_row, text="Detect", width=60, height=26, font=(FONT, 12),
                      command=self.detect_skills).pack(side="left", padx=(6, 0))

        self.lbl_status = self.label(self.main_frame, "", 11, color=MUTED, anchor="w", height=16)
        self.lbl_status.pack(fill="x", padx=10, pady=(3, 3))

        nav = ctk.CTkFrame(self.main_frame, fg_color=BG)
        nav.pack(side="bottom", fill="x", padx=8, pady=(2, 6))
        for col, (text, cmd) in enumerate((("Character", self.toggle_character), ("Stats", self.toggle_stats))):
            nav.grid_columnconfigure(col, weight=1, uniform="n")
            ctk.CTkButton(nav, text=text, height=32, font=(HEAD, 14), command=cmd).grid(
                row=0, column=col, sticky="ew", padx=(0 if col == 0 else 6, 0))

        # panel oceny przedmiotu
        self.eval_frame = ctk.CTkFrame(self.main_frame, fg_color=CARD, border_width=1, border_color=CARD_EDGE)
        head = ctk.CTkFrame(self.eval_frame, fg_color=BTN)
        head.pack(fill="x", padx=1, pady=(1, 0))
        self.lbl_e_title = ctk.CTkLabel(head, text="", font=(HEAD, 16, "bold"), text_color=HIGHLIGHT,
                                        wraplength=420, height=30)
        self.lbl_e_title.pack(padx=8, pady=2)
        ctk.CTkFrame(self.eval_frame, height=1, fg_color=CARD_EDGE).pack(fill="x", padx=1)

        self.body = ctk.CTkFrame(self.eval_frame, fg_color=CARD)
        self.body.pack(fill="x", padx=2)
        self.lbl_e_msg = self.label(self.body, "", 13, color=TEXT, justify="center", wraplength=410)
        self.detail = ctk.CTkFrame(self.body, fg_color=CARD)
        self.badge = ctk.CTkLabel(self.detail, text="", font=(HEAD, 22, "bold"), text_color=MUTED, height=30)
        self.badge.pack(pady=(4, 0))
        self.lbl_e_advice = self.label(self.detail, "", 12, color=TEXT, height=16)
        self.lbl_e_advice.pack()
        self.lbl_e_where = self.label(self.detail, "", 12, color=MUTED, height=16)
        self.lbl_e_where.pack(pady=(0, 4))
        self.rows_frame = ctk.CTkFrame(self.detail, fg_color=CARD)
        self.rows_frame.pack(fill="x", padx=12)
        self.lbl_e_stats = self.label(self.detail, "", 11, color=MUTED, anchor="w", justify="left", wraplength=410)
        self.lbl_e_stats.pack(fill="x", padx=12, pady=(2, 0))
        self.separator(self.detail)
        self.lbl_e_notes = self.label(self.detail, "", 12, color=TEXT, anchor="w", justify="left", wraplength=410)
        self.lbl_e_notes.pack(fill="x", padx=12, pady=(0, 2))

        btns = self.eval_buttons = ctk.CTkFrame(self.eval_frame, fg_color=CARD)
        btns.pack(fill="x", padx=8, pady=(2, 8))
        ctk.CTkButton(btns, text="Full comparison", height=30, font=(HEAD, 13), width=150,
                      command=self.open_compare).pack(side="left")
        self.btn_upg = ctk.CTkButton(btns, text="How to improve", height=30, font=(HEAD, 13), width=150,
                                     command=self.request_upgrades)
        self.btn_upg.pack(side="left", padx=(6, 0))
        ctk.CTkButton(btns, text="Collapse", height=30, width=80, font=(FONT, 12), fg_color=CARD,
                      text_color=MUTED, command=self.collapse_eval).pack(side="right")

        # ustawienia
        self.settings_frame = ctk.CTkFrame(self.main_frame, fg_color=PANEL, border_width=1, border_color=LINE)
        self.label(self.settings_frame, "PoE account (e.g. Name#1234)", 12, color=MUTED).pack(pady=(6, 0))
        self.entry_account = ctk.CTkEntry(self.settings_frame, width=220, height=28, font=(FONT, 13))
        self.entry_account.insert(0, self.account)
        self.entry_account.pack(pady=(2, 4))
        ctk.CTkButton(self.settings_frame, text="Save and load characters", font=(HEAD, 13), height=30,
                      command=self.change_account).pack(pady=(0, 6))
        self.lbl_versions = self.label(self.settings_frame, "Path of Building: loading...", 10, color=MUTED,
                                       wraplength=420, justify="left")
        self.lbl_versions.pack(pady=(0, 2), padx=8)
        self.label(self.settings_frame, f"v{APP_VERSION}  ·  data folder: {DATA_DIR}", 10, color=MUTED,
                   wraplength=420, justify="left").pack(pady=(0, 2), padx=8)
        self.label(self.settings_frame, f"by VanderoSkyo  ·  {GGG_NOTICE}", 10, color=MUTED,
                   wraplength=420, justify="left").pack(pady=(0, 6), padx=8)
        self.auto_var = tk.BooleanVar(value=self.cfg.get("auto_compare", True))
        ctk.CTkSwitch(self.settings_frame, text="Open item analysis automatically", font=(FONT, 12),
                      variable=self.auto_var, command=self.on_auto_toggle).pack(pady=(0, 8))

    def eval_rows(self, best):
        """Before -> after -> change, the changed values first. DPS, EHP and Life are always listed."""
        names = {"DPS": "DPS", "EHP": "Effective hit pool", "LIFE": "Life", "ES": "Energy Shield", "MANA": "Mana",
                 "FIRE": "Fire resistance", "COLD": "Cold resistance", "LIGHTNING": "Lightning resistance",
                 "CHAOS": "Chaos resistance"}
        rows = [r for r in compare_table(best) if r["label"] in names
                and (r["label"] in ("DPS", "EHP", "LIFE") or r["color"] != MUTED)]
        order = ["EHP", "DPS", "FIRE", "COLD", "LIGHTNING", "CHAOS", "LIFE", "ES", "MANA"]     # most important first
        rows.sort(key=lambda r: (r["color"] == MUTED, order.index(r["label"])))
        for w in self.rows_frame.winfo_children():
            w.destroy()
        self.rows_frame.grid_columnconfigure(0, weight=1)
        for i, r in enumerate(rows):
            line = 2 * i
            ctk.CTkFrame(self.rows_frame, height=1, fg_color="#2c2418").grid(row=line, column=0, columnspan=3, sticky="ew")
            # resistances over the cap make long texts, so before/after go under each other
            cur, new = r["cur"], r["new"]
            arrow = "\n→ " if len(cur) + len(new) > 16 else "  →  "
            change = r["change"].split("  (")[0]          # the percentage is in the full comparison
            if r["color"] == MUTED and change in ("+0", "-0"):
                change = "—"
            for col, text, color, anchor, bold in ((0, names[r["label"]], TEXT, "w", False),
                                                   (1, f"{cur}{arrow}{new}", MUTED, "e", False),
                                                   (2, change, r["color"], "e", True)):
                ctk.CTkLabel(self.rows_frame, text=text, font=(FONT, 13, "bold" if bold else "normal"),
                             text_color=color, anchor=anchor, justify="right", height=22,
                             width=(130, 160, 92)[col]).grid(row=line + 1, column=col, sticky="ew")

    def resize(self):
        # wysokosc dopasowana do zawartosci (zamiast recznych liczb, przez ktore ucinalo przyciski)
        self.root.update_idletasks()
        h = self.outer_frame.winfo_reqheight()
        self.root.geometry(f"480x{h}")

    def set_status(self, text, color=MUTED):
        self.lbl_status.configure(text=text, text_color=color)

    def start_drag(self, e):
        self._dx, self._dy = e.x, e.y

    def do_drag(self, e):
        x = self.root.winfo_x() + e.x - self._dx
        y = self.root.winfo_y() + e.y - self._dy
        self.root.geometry(f"+{x}+{y}")

    def close(self):
        self.save_config()
        for w in (self.stats_win, self.compare_win, self.char_win, self.map_win, self.upg_win):
            try:
                w.win.destroy()
            except Exception:
                pass
        self.root.destroy()

    # --- Character window: equipment, config, health, weights, map
    def char_settings(self):
        store = self.cfg.setdefault("char_settings", {})
        return store.setdefault(self.current_char or "", {"config": {}, "flasks": {}})

    def toggle_character(self):
        if self.char_win.visible:
            self.char_win.hide()
        else:
            self.char_win.show()
            self.char_win.load_config_controls(self.char_settings())
            self.refresh_character_tabs(True)

    def refresh_character_tabs(self, include_weights=False):
        if not (self.engine_ready and self.current_char):
            return
        self.worker.tasks.put(("equipment", None))
        self.worker.tasks.put(("health", None))
        if include_weights:
            self.worker.tasks.put(("weights", None))

    def on_flask_toggle(self, slot, active):
        self.char_settings().setdefault("flasks", {})[slot] = bool(active)
        self.save_config()
        self.set_status("Recalculating...", MUTED)
        self.worker.tasks.put(("flask", (slot, bool(active))))

    def on_config_change(self):
        values = self.char_win.get_config_values()
        self.char_settings()["config"] = values
        self.save_config()
        self.set_status("Recalculating...", MUTED)
        self.worker.tasks.put(("config", values))

    def apply_target(self, drop):
        """Uses the slot chosen in the Equipment tab as the comparison target when the item fits there."""
        target = self.compare_target
        if not target:
            return drop
        cls = drop.get("item_class", "")
        fits = target in drop["slots"] or (
            drop["slots"] == ["@AUTO"] and ((target.startswith("Flask") and "flask" in cls)
                                            or (target.startswith("Jewel") and "jewel" in cls)))
        return dict(drop, slots=[target]) if fits else drop

    def toggle_stats(self):
        if self.stats_win.visible:
            self.stats_win.hide()
        else:
            self.stats_win.show()
            self.request_sidebar()

    def request_sidebar(self):
        if self.engine_ready and self.current_char:
            self.worker.tasks.put(("sidebar", None))

    def prompt_account(self):
        if not self.settings_open:
            self.toggle_settings()
        self.set_status("Enter your PoE account name (Name#1234) and press Save.", WARN)

    def on_auto_toggle(self):
        self.cfg["auto_compare"] = bool(self.auto_var.get())
        self.save_config()

    def toggle_settings(self):
        if self.settings_open:
            self.settings_frame.pack_forget()
        else:
            self.settings_frame.pack(fill="x", padx=8, pady=(0, 6))
        self.settings_open = not self.settings_open
        self.resize()

    def collapse_eval(self):
        self.eval_frame.pack_forget()
        self.eval_open = False
        self.upg_win.hide()
        self.resize()

    # --- postacie
    def load_characters(self):
        try:
            self.results.put(("chars", fetch_characters(self.account)))
        except Exception as e:
            self.results.put(("error", ("chars", str(e)[:200])))

    def change_account(self):
        new = self.entry_account.get().strip()
        if new:
            self.account = new
            self.save_config()
            self.set_status("Loading characters...", MUTED)
            threading.Thread(target=self.load_characters, daemon=True).start()
            self.toggle_settings()

    def on_switch_character(self, name):
        self.current_char = name
        self.save_config()
        self.start_sync()

    def start_sync(self):
        if not self.current_char or not self.engine_ready or self.syncing:
            return
        char = next((c for c in self.chars if c.get("name") == self.current_char), None)
        if not char:
            return
        self.syncing = True
        self.set_status("Fetching character and calculating in PoB...", MUTED)
        pinned = self.cfg.get("pinned_skills", {}).get(self.current_char, "")
        self.worker.tasks.put(("sync", (self.account, char, pinned, self.char_settings())))

    def auto_refresh(self):
        self.start_sync()
        self.root.after(REFRESH_SECONDS * 1000, self.auto_refresh)

    def on_skill_change(self, label):
        gi = self.skill_map.get(label)
        if gi:
            self.pin_skill(self.skill_names.get(label, ""))
            self.set_status("Recalculating...", MUTED)
            self.worker.tasks.put(("select_skill", gi))

    def pin_skill(self, name):
        """Zapamietuje wybrana umiejetnosc dla biezacej postaci (nie zmieni sie sama przy odswiezaniu)."""
        if name and self.current_char:
            self.cfg.setdefault("pinned_skills", {})[self.current_char] = name
            self.save_config()

    def detect_skills(self):
        if not self.engine_ready or not self.current_char:
            return
        self.set_status("Scanning all skills...", MUTED)
        self.worker.tasks.put(("scan", None))

    # --- wyswietlanie statystyk
    def show_stats(self, st):
        self.v_dps.configure(text=f"{st['DPS']:,.0f}")
        self.v_ehp.configure(text=f"{st['EHP']:,.0f}")
        self.v_life.configure(text=f"Life {st['LIFE']:,.0f}")
        self.v_es.configure(text=f"Energy Shield {st['ES']:,.0f}")
        for (value, total), key in ((self.v_fire, "FIRE"), (self.v_cold, "COLD"), (self.v_light, "LIGHT"),
                                    (self.v_chaos, "CHAOS")):
            low = st[key] < (0 if key == "CHAOS" else 75)
            full = st.get(key + "_T", st[key])
            value.configure(text=("⚠ " if low else "") + f"{st[key]:.0f}%")
            total.configure(text=f"({full:.0f}%)", text_color=BAD if low else MUTED)

    def show_skills(self, skills, current):
        # ukrywamy tylko te, ktorych DPS jest znany i rowny 0; reszta (jeszcze nie liczona) zostaje na liscie
        usable = [s for s in skills if s.get("dps") is None or s.get("dps", 0) > 0]
        usable.sort(key=lambda s: (-(s.get("dps") or -1), s["g"], s["i"]))
        self.skill_map, self.skill_names = {}, {}
        labels = []
        current_label = None
        for s in usable[:20]:
            dps = f"  ·  {s['dps']:,.0f}" if s.get("dps") else ""
            label = f"{s['name']} (gr. {s['g']}){dps}"
            self.skill_map[label] = (s["g"], s["i"])
            self.skill_names[label] = s["name"]
            labels.append(label)
            if current and s["g"] == current.get("g") and s["i"] == current.get("i"):
                current_label = label
        if not labels:
            labels = ["(no skills found)"]
        self.skill_menu.configure(values=labels)
        self.skill_menu.set(current_label or labels[0])

    def update_skill_dps(self, dps):
        """Keeps the DPS shown next to the selected skill in step with config and flask changes."""
        old = self.skill_menu.get()
        if dps is None or old not in self.skill_map:
            return
        new = old.split("  ·  ")[0] + (f"  ·  {dps:,.0f}" if dps else "")
        if new == old:
            return
        self.skill_map[new] = self.skill_map.pop(old)
        self.skill_names[new] = self.skill_names.pop(old)
        self.skill_menu.configure(values=[new if v == old else v for v in self.skill_menu.cget("values")])
        self.skill_menu.set(new)

    # --- ocena przedmiotu
    def show_eval_frame(self):
        if not self.eval_open:
            self.eval_frame.pack(fill="x", padx=8, pady=(0, 6))
            self.eval_open = True

    def show_evaluation(self, data):
        drop, results = data["drop"], data["results"]
        ev = evaluate(results)
        best = ev["best"]
        self.current_drop = drop
        self.best_slot = best["r"]["slot"]
        self.last_results = results
        self.last_analysis = None
        self.dead_lines = []
        self.upg_win.hide()
        self.btn_upg.configure(state="normal", text="How to improve")

        self.lbl_e_msg.pack_forget()
        self.eval_buttons.pack(fill="x", padx=8, pady=(2, 8))
        self.eval_mode = "detail"
        self.lbl_e_title.configure(text=drop["name"][:60])
        self.lbl_e_where.configure(text=ev["where"])
        self.badge.configure(text=f"◆  {ev['verdict'].capitalize()}  ◆",
                             text_color=ev["color"])
        self.lbl_e_advice.configure(text=ev["advice"])
        self.eval_rows(best)
        # ES and Mana already have their own rows
        other = "   ".join(p for p in ev["stats"].split("   ") if not p.startswith(("ES ", "Mana ")))
        self.lbl_e_stats.configure(text=other, height=16 if other else 1)
        self.lbl_e_notes.configure(text="Analysing modifiers...")
        self.detail.pack(fill="x")
        self.show_eval_frame()
        self.resize()

    def show_tips(self, data):
        if not self.current_drop or data["drop"]["raw"] != self.current_drop["raw"]:
            return  # w miedzyczasie skopiowano inny przedmiot
        self.last_analysis = data["analysis"]
        notes, self.dead_lines = build_notes(data["best"], data["analysis"])
        if self.compare_win.visible:
            self.show_compare()
        self.lbl_e_notes.configure(text="\n".join(notes) if notes else "No additional notes.")

    def show_message(self, title, text):
        self.current_drop = None
        self.upg_win.hide()
        self.detail.pack_forget()
        self.eval_mode = "msg"
        self.lbl_e_title.configure(text=title)
        self.lbl_e_msg.configure(text=text)
        self.lbl_e_msg.pack(fill="x", padx=12, pady=(8, 8))
        self.eval_buttons.pack_forget()
        self.show_eval_frame()
        self.resize()

    # --- porownanie obok siebie
    def open_compare(self):
        self.map_win.hide()
        self.upg_win.hide()
        if not self.current_drop or not self.best_slot:
            return
        if self.best_slot in self.equipped_cache:
            self.show_compare()
            return
        self.compare_pending = True
        self.show_compare()                       # okno od razu, dane uzupelnia sie po chwili
        self.worker.tasks.put(("equipped", self.best_slot))

    def show_compare(self):
        if not self.current_drop or not self.last_results:
            return
        ev = evaluate(self.last_results)
        best_r = ev["best"]["r"]
        self.compare_win.show_data(self.current_drop, ev, self.last_analysis,
                                   self.equipped_cache.get(self.best_slot), best_r.get("label") or self.best_slot)

    # --- pomysly na ulepszenia
    def request_upgrades(self):
        if not self.current_drop or not self.best_slot:
            return
        self.compare_win.hide()                 # they share the same place on screen
        self.map_win.hide()
        self.btn_upg.configure(state="disabled", text="Checking...")
        self.set_status("Calculating upgrade ideas...", MUTED)
        self.upg_win.waiting(self.current_drop["name"])
        self.worker.tasks.put(("upgrades", (self.current_drop, self.best_slot)))

    def show_upgrades(self, data):
        if not self.current_drop or data["drop"]["raw"] != self.current_drop["raw"]:
            return
        self.btn_upg.configure(state="normal", text="How to improve")
        self.upg_win.set_data(self.current_drop["name"], data["data"])
        self.set_status(f"{self.current_char} · {time.strftime('%H:%M:%S')}", MUTED)

    # --- odbior wynikow z watku PoB
    def process_results(self):
        try:
            while True:
                kind, data = self.results.get_nowait()
                self.handle_result(kind, data)
        except queue.Empty:
            pass
        self.root.after(100, self.process_results)

    def handle_result(self, kind, data):
        if kind == "status":
            self.set_status(data, MUTED)
        elif kind == "engine_ready":
            self.engine_ready = True
            self.engine_info = data
            ver = (data.get("pob") or "").lstrip("v")
            ext = bool(data.get("caps", {}).get("safe_nav"))
            self.lbl_versions.configure(
                text=f"Path of Building {ver or 'unknown'}  ·  {data.get('jit') or 'LuaJIT ?'}  ·  "
                     f"syntax extensions: {'yes' if ext else 'NO - update lupa'}",
                text_color=MUTED if ext else WARN)
            if not ext:
                self.set_status("The embedded Lua engine is outdated - run update_libraries.bat (newest Path of "
                                "Building versions need it).", WARN)
            elif ver and ver[:1].isdigit() and not ver.startswith(TESTED_POB):
                self.set_status(f"PoB {ver} ready (app developed with {TESTED_POB}) - report issues if numbers look off.", MUTED)
            else:
                self.set_status(f"PoB ready ({ver or 'unknown version'}).", MUTED)
            self.start_sync()
        elif kind == "bad_pob":
            bad, jit = data
            if self.cfg.get("skip_pob_lua") != jit:
                self.cfg["skip_pob_versions"] = []
            skipped = self.cfg.setdefault("skip_pob_versions", [])
            if bad not in skipped:
                skipped.append(bad)
            self.cfg["skip_pob_lua"] = jit
            self.save_config()
            self.set_status(f"PoB {bad} needs newer Lua features than this app's engine has - using a tested version. "
                            "Updating the app or its libraries may enable it.", WARN)
        elif kind == "fatal":
            self.set_status(data, BAD)
        elif kind == "chars":
            self.chars = sorted(data, key=lambda c: c.get("lastLoginTime", 0), reverse=True)
            names = [c["name"] for c in self.chars]
            self.char_menu.configure(values=names)
            saved = self.cfg.get("active_character")
            self.current_char = saved if saved in names else names[0]
            self.char_menu.set(self.current_char)
            self.start_sync()
        elif kind == "synced":
            self.syncing = False
            self.equipped_cache = {}
            self.show_stats(data["stats"])
            self.show_skills(data["skills"], data["current"])
            self.update_skill_dps(data["stats"].get("DPS"))      # remembered config/flasks may have changed it
            ch = next((c for c in self.chars if c.get("name") == data["char"]), {})
            self.set_status(f"{data['char']} · lvl {ch.get('level', '?')} · {time.strftime('%H:%M:%S')}", MUTED)
            if self.stats_win.visible:
                self.request_sidebar()
            if self.char_win.visible:
                self.char_win.load_config_controls(self.char_settings())
                self.refresh_character_tabs(True)
        elif kind == "scanned":
            self.show_stats(data["stats"])
            self.show_skills(data["skills"], data["current"])
            cur = data["current"]
            name = next((s["name"] for s in data["skills"] if s["g"] == cur.get("g") and s["i"] == cur.get("i")), "")
            self.pin_skill(name)
            self.set_status(f"{self.current_char} · main skill: {name} · {time.strftime('%H:%M:%S')}", MUTED)
            if self.stats_win.visible:
                self.request_sidebar()
        elif kind == "equipment":
            self.char_win.set_equipment(data)
        elif kind == "health":
            self.char_win.set_health(data)
        elif kind == "weights":
            self.char_win.set_weights(data)
        elif kind == "map":
            self.compare_win.hide()               # they all pop up in the same place
            self.upg_win.hide()
            self.map_win.set_map(data)
            self.map_win.show()
            self.set_status(f"Map rated for your build: {data['verdict']}", MUTED)
        elif kind == "stats":
            self.show_stats(data)
            self.update_skill_dps(data.get("DPS"))
            self.set_status(f"{self.current_char} · {time.strftime('%H:%M:%S')}", MUTED)
            if self.char_win.visible:
                self.refresh_character_tabs(True)
            if self.stats_win.visible:
                self.request_sidebar()
        elif kind == "sidebar":
            pob = (getattr(self, "engine_info", {}) or {}).get("pob") or ""
            self.stats_win.set_lines(data, f"{self.current_char or ''} · PoB {pob}".strip(" ·"))
        elif kind == "compared":
            self.show_evaluation(data)
            self.set_status(f"{self.current_char} · {time.strftime('%H:%M:%S')}", MUTED)
            if self.cfg.get("auto_compare", True):
                self.open_compare()
        elif kind == "tips":
            self.show_tips(data)
        elif kind == "upgrades":
            self.show_upgrades(data)
        elif kind == "equipped":
            self.equipped_cache[data["slot"]] = data["data"]
            self.compare_pending = False
            if self.compare_win.visible:
                self.show_compare()
        elif kind == "error":
            where, msg = data
            self.syncing = False
            self.set_status(f"Error ({where}): {msg}", BAD)
            if where == "equipped":
                self.compare_pending = False
            if where in ("compare", "upgrades"):
                self.btn_upg.configure(state="normal", text="How to improve")
                if where == "compare":
                    self.show_message("Could not evaluate the item", msg)

    # --- schowek
    def poll_clipboard(self):
        try:
            clip = pyperclip.paste()
            seq = clipboard_sequence()
            # copying the same map again brings its closed window back
            again = seq != self.clip_seq and not self.map_win.visible and map_safety.parse_map(clip or "")
            self.clip_seq = seq
            if clip and (clip != self.last_clip or again):
                self.last_clip = clip
                map_info = map_safety.parse_map(clip)
                if map_info:
                    if self.engine_ready and self.current_char:
                        self.set_status("Rating the map for your build...", MUTED)
                        self.worker.tasks.put(("map", map_info))
                    else:
                        self.show_message("Please wait", "PoB is still loading - copy the map again in a moment.")
                    self.root.after(300, self.poll_clipboard)
                    return
                drop = classify_drop(clip)
                if drop:
                    if not drop["slots"]:
                        self.show_message(drop["name"][:52], "This item type is not supported yet.")
                    elif not self.engine_ready or not self.current_char:
                        self.show_message("Please wait", "PoB is still loading.")
                    else:
                        self.set_status("Evaluating item...", MUTED)
                        self.worker.tasks.put(("compare", self.apply_target(drop)))
        except Exception:
            pass
        self.root.after(300, self.poll_clipboard)

    def run(self):
        self.root.mainloop()


def migrate_old_files():
    """Older development versions kept config next to the script; carry the settings over once."""
    for name in ("config.json", "account_cache.json"):
        old, new = os.path.join(SCRIPT_DIR, name), os.path.join(DATA_DIR, name)
        try:
            if os.path.isfile(old) and not os.path.exists(new):
                shutil.copy2(old, new)
        except Exception:
            pass


def run_selftest():
    """For the build scripts/CI: checks that every dependency is present in the (frozen) application."""
    problems, info = [], []
    try:
        import customtkinter, requests, pyperclip  # noqa: F401
        import pob_updater  # noqa: F401
        from pob_engine import LuaRuntime
        lua = LuaRuntime()
        assert lua.eval("1 + 1") == 2
        missing = [n for n in FONT_FILES if not os.path.isfile(os.path.join(font_dir(), n))]
        assert not missing, f"fonts missing from the build: {missing}"
        info.append("luajit=" + str(lua.eval("jit and jit.version or ''")))
        info.append("safe_navigation=" + str(lua.eval("loadstring('local a = nil local b = a?.x') ~= nil")))
    except Exception:
        problems.append(traceback.format_exc())
    try:
        with open(os.path.join(DATA_DIR, "selftest.txt"), "w", encoding="utf-8") as f:
            f.write(("OK\n" if not problems else "FAILED\n") + "\n".join(info + problems))
    except Exception:
        pass
    return 1 if problems else 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(run_selftest())
    try:
        migrate_old_files()
        App().run()
    except Exception:
        log("CRITICAL ERROR:\n" + traceback.format_exc())
        try:
            from tkinter import messagebox
            messagebox.showerror("PoE Assistant", f"The application crashed.\nDetails were saved to:\n{LOG_FILE}")
        except Exception:
            pass
