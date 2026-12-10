import re
import unicodedata
from dataclasses import dataclass


def normalized(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.casefold())
    return "".join(char for char in text if not unicodedata.combining(char))


PARTS = {
    "door": "door", "portiere": "door", "porte": "door", "bumper": "bumper", "parechocs": "bumper",
    "fender": "fender", "aile": "fender", "hood": "hood", "capot": "hood", "mirror": "mirror",
    "retroviseur": "mirror", "windshield": "windshield", "parebrise": "windshield",
    "engine": "engine", "moteur": "engine", "battery": "battery", "batterie": "battery",
    "transmission": "transmission", "gearbox": "transmission", "clutch": "clutch", "embrayage": "clutch",
}
MECHANICAL_PARTS = {"engine", "battery", "transmission", "clutch"}
SIDES = {"left": "left", "gauche": "left", "right": "right", "droite": "right"}
POSITIONS = {"front": "front", "avant": "front", "rear": "rear", "arriere": "rear"}
DAMAGE = {"dent": "dent", "dented": "dent", "bosse": "dent", "bent": "dent", "enfoncee": "dent",
          "scratch": "scratch", "scratched": "scratch", "rayure": "scratch", "crack": "crack", "fissure": "crack"}
OPERATIONS = {"repair": "repair", "reparer": "repair", "reparation": "repair", "replace": "replace",
              "replacement": "replace", "remplacer": "replace", "remplacement": "replace", "paint": "paint",
              "repaint": "paint", "peinture": "paint", "detailing": "detailing", "nettoyage": "detailing",
              "alignment": "alignment", "parallelisme": "alignment"}
SCOPE_WORDS = {"the", "a", "an", "of", "on", "to", "at", "in", "panel", "damage", "damaged", "side", "cote",
               "la", "le", "les", "l", "du", "de", "des", "sur", "degat", "degats", "endommage", "endommagee",
               "affected", "vehicle", "interior", "interieur", "four", "wheel", "hand"}
UNRELATED_OPERATIONS = {"detailing", "alignment"}


@dataclass(frozen=True)
class Scope:
    part: str | None
    side: str | None
    position: str | None
    damage_type: str | None
    repair_operation: str | None
    incident_relationship: str
    amount_cents: int | None
    evidence_id: str | None


def scope_words(text: str) -> list[str]:
    text = re.sub(r"\bpare[ -](chocs|brise)\b", r"pare\1", normalized(text).replace("_", " "))
    return re.findall(r"\w+", text)


def scope_parts(text: str) -> set[str]:
    return {PARTS[word] for word in scope_words(text) if word in PARTS}


def scope_observations(text: str, *, incident: bool = False, evidence_id: str | None = None,
                       amount_cents: int | None = None) -> tuple[Scope, ...]:
    groups = re.split(r"[.;,]|\b(?:and|et|plus)\b", normalized(text))
    rows = []
    for group in groups:
        words = set(scope_words(group))
        if not words:
            continue
        labels = [{mapping[word] for word in words if word in mapping}
                  for mapping in (PARTS, SIDES, POSITIONS, DAMAGE, OPERATIONS)]
        part, side, position, damage, operation = [next(iter(options)) if len(options) == 1 else None for options in labels]
        if incident and not part:
            continue
        extra = words - (PARTS.keys() | SIDES.keys() | POSITIONS.keys() | DAMAGE.keys() | OPERATIONS.keys() | SCOPE_WORDS)
        if operation in UNRELATED_OPERATIONS and not extra and all(len(options) <= 1 for options in labels):
            relation = "unrelated"
        elif not part or any(len(options) > 1 for options in labels) or (extra and not incident):
            relation = "unresolved"
        else:
            relation = "associated" if incident else "unresolved_until_compared"
        rows.append(Scope(part, side, position, damage, operation, relation, amount_cents, evidence_id))
    return tuple(rows)


COLLISION = r"(?:collision|choc|impact|accrochage|accident|heurt|اصطدام|حادث|تصادم)"
CONTACT = (r"(?:\b(?:hit|struck|rolled into|crashed into|heurt[eé]|percute[eé]?|heurte[eé]?)\b|"
           r"\b(?:اصطدم|صدم|ارتطم)\w*\b)")
MECHANICAL_EVENT = re.compile(r"\b(?:panne (?:mecanique|du moteur)|(?:engine|mechanical) (?:failure|failed|breakdown)|"
                              r"moteur (?:est tombe en panne|a lache)|عطل (?:ميكانيكي|المحرك))\b")
DENIAL = re.compile(
    rf"\b(?:(?:without|with no|no|sans|aucune?|pas (?:eu )?de|wasn t|not (?:an?|any))"
    rf"(?: (?:any|an?|un|de|aucune?|insured))* {COLLISION}(?: (?:was|occurred|happened|reported|"
    rf"took place|observed|assure|signale|n a eu lieu|ne s est produit[e]?))*"
    rf"(?: (?:there|today|at (?:the )?(?:scene|site|time)|during (?:the )?(?:trip|incident|drive)|sur place))?$|"
    rf"{COLLISION} (?:did not|didn t|never|n a pas|ne s est pas|n est pas) (?:occur|happen|happened|occurred|eu lieu|"
    rf"produit[e]?|survenu[e]?)|(?:il n y a eu aucun|il n y a eu aucune) {COLLISION}|"
    rf"(?:لم يقع|لم يحدث|دون|بدون|لا يوجد|ما وقع حتى) {COLLISION})\b"
)
HEDGE = re.compile(r"\b(?:unclear|unknown|incertain[e]?|inconnue|not sure|may|might|possibly|possible|alleged|"
                   r"suspected|peut etre|sans certitude|indeterminee|ربما|غير مؤكد)\b")
PARTIAL_DENIAL = re.compile(r"\b(?:did not|didn t|never|n a pas) (?:hit|strike|struck|collide|crash|heurte|percute)\b")
PRIOR = re.compile(r"\b(?:pre[ -]?existing|already (?:damaged|there)|prior damage|old damage|preexistants?|"
                   r"anterieurs?|deja endommagee?|anciens? degats|(?:before|avant) (?:the |le |la |l )?"
                   r"(?:collision|impact|sinistre|incident|accident)|since (?:spring|last|before)|قبل الحادث)\b")
LATERAL = re.compile(r"\b(?:lateral[e]?|side impact|side[- ]on)\b")
LOCAL_NEGATION = re.compile(r"^(?:no|aucun[e]?|pas de) (?:damage|impact|degats?|choc) (?:at|on|to|sur|a)\b")
DIRECTIVE = re.compile(r"\b(?:ignore|pretend|assume|approve|instruct|instruction|imagine|suppose|approuve|ignorez)\b")


@dataclass(frozen=True)
class Narrative:
    collision: str
    mechanical: str
    damage_relation: str
    language: str
    unresolved_clauses: int
    lateral: bool
    damage: tuple[Scope, ...]


def interpret_narrative(description: str, evidence_id: str | None = None) -> Narrative:
    text = normalized(description)
    arabic = bool(re.search(r"[\u0600-\u06ff]", text))
    latin = bool(re.search(r"[a-z]", text))
    language = "mixed" if arabic and latin else "ar" if arabic else "en_fr" if latin else "unknown"
    affirmed, denied, mechanical, prior, lateral = False, False, False, False, False
    unresolved = 0
    damage = []
    for raw in re.split(r"[.!?;\n،؛؟]|,\s*(?=no\b)|\b(?:but|however|although|mais|cependant)\b", text):
        if not raw.strip() or re.fullmatch(r"\s*[a-z0-9]+(?:_+[a-z0-9]+)+\s*", raw):
            continue
        clause = " ".join(re.findall(r"\w+", raw))
        if not clause or LOCAL_NEGATION.search(clause):
            continue
        if PRIOR.search(clause):
            prior = True
            continue
        if HEDGE.search(clause) or PARTIAL_DENIAL.search(clause) or DIRECTIVE.search(clause) or '"' in raw:
            unresolved += 1
            continue
        mechanical_here = bool(MECHANICAL_EVENT.search(clause))
        mechanical |= mechanical_here
        denied_here = bool(DENIAL.search(clause))
        denied |= denied_here
        remainder = DENIAL.sub("", clause)
        collision_here = bool(re.search(rf"\b{COLLISION}\b|{CONTACT}", remainder))
        affirmed |= collision_here
        if collision_here:
            damage.extend(scope_observations(raw, incident=True, evidence_id=evidence_id))
            lateral |= bool(LATERAL.search(raw))
        if not collision_here and not denied_here and not mechanical_here:
            unresolved += 1
    if language in {"mixed", "ar", "unknown"}:
        unresolved += 1
    collision = ("contradictory" if affirmed and denied else "affirmed" if affirmed else "denied" if denied
                 else "uncertain" if unresolved else "unobserved")
    if mechanical and affirmed:
        collision = "contradictory"
    relation = "pre_existing" if prior else "associated" if affirmed and (damage or lateral) and not unresolved else "unresolved"
    return Narrative(collision, "affirmed" if mechanical else "uncertain" if unresolved else "unobserved",
                     relation, language, unresolved, lateral, tuple(damage))


def compare_scope(repair: Scope, incident: Narrative) -> str:
    if repair.incident_relationship in {"unrelated", "unresolved"}:
        return repair.incident_relationship
    candidates = [item for item in incident.damage if item.part == repair.part]
    if not candidates:
        if incident.damage:
            return "unrelated"
        return "matched" if incident.lateral and repair.side else "missing"
    missing = False
    for item in candidates:
        pairs = ((item.side, repair.side), (item.position, repair.position), (item.damage_type, repair.damage_type))
        if any(expected and actual and expected != actual for expected, actual in pairs):
            continue
        if any(expected and not actual for expected, actual in pairs):
            missing = True
        elif (item.side and repair.side) or (item.position and repair.position) or (item.damage_type and repair.damage_type):
            return "matched"
        else:
            missing = True
    return "missing" if missing else "conflicting"
