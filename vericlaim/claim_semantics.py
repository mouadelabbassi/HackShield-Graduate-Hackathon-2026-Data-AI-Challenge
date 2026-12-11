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
EVENT_DENIED = re.compile(
    rf"\b(?:(?:without|with no|no|sans|aucune?|pas (?:eu )?de|n y a pas eu de|wasn t|was not|not (?:an?|any))"
    rf"(?: (?:any|an?|un|de|aucune?|insured))* {COLLISION}|"
    rf"{COLLISION} (?:did not|didn t|never|n a pas|ne s est pas|n est pas) "
    rf"(?:occur|happen|eu lieu|produit[e]?|survenu[e]?)|"
    rf"{COLLISION} (?:was ruled out|was excluded|a ete exclu[e]?)|"
    rf"(?:ruled out|exclut) (?:the |le |la )?{COLLISION})\b"
)
HEDGE = re.compile(r"\b(?:unclear|unknown|incertain[e]?|inconnue|not sure|may|might|possibly|possible|alleged|"
                   r"suspected|apparently|could have|cannot (?:confirm|exclude)|whether|aurai[st]|auraient|"
                   r"peut etre|sans certitude|indeterminee|suppose[e]?|eventuel(?:le)?|probable)\b")
CONDITIONAL = re.compile(r"\b(?:if|unless|would|imagine|si|supposons|en cas de|a condition que|or|ou)\b")
NEGATION = re.compile(r"\b(?:no|not|never|neither|sans|aucune?|jamais|pas|ni|absence de|absence of)\b|"
                      r"\b(?:didn|wasn|isn|weren|hadn|couldn) t\b")
LOCAL_NEGATION = re.compile(r"^(?:no|aucun[e]?|pas de) (?:damage|impact|degats?|dommages?|choc) (?:at|on|to|sur|a)\b")
DAMAGE_DENIED = re.compile(
    r"\b(?:undamaged|unscathed|intacte?s?|without (?:any )?damage|sans (?:aucun )?(?:degats?|dommages?)|"
    r"(?:no|aucun[e]?|pas de) (?:new |nouveaux? )?(?:damage|degats?|dommages?)|"
    r"(?:not|never|pas|jamais) (?:been |ete )?(?:damaged|affected|dented|cracked|scratched|"
    r"endommage\w*|abime\w*|touche\w*|cause\w*|lie\w*)|"
    r"n a (?:endommage|abime|touche|affecte|cause) ni|"
    r"(?:did not|didn t|n a pas) (?:damage|affect|cause|endommager|subi[r]?|abimer))\b"
)
EVENT_CONTEXT = re.compile(
    r"\b(?:occurred|happened|took place|survenu[e]?|eu lieu|damaged|dented|affected|cracked|scratched|"
    r"endommage\w*|abime\w*|enfonce\w*|cause[d]?|while|during|parking|a faible vitesse)\b"
)
DIRECT_DAMAGE = re.compile(
    rf"\b{COLLISION} (?:directly |a |was the cause of )?(?:damaged|dented|affected|cracked|scratched|"
    rf"bent|caused|endommage\w*|abime\w*|enfonce\w*|cause\w*)\b|"
    rf"\b(?:damaged|dented|cracked|endommage\w*|abime\w*) (?:in|by|during|par|dans|lors de) "
    rf"(?:the |a |le |la |l |un |une )?{COLLISION}\b"
)
CONTACT_ZONE = re.compile(rf"\b{COLLISION} (?:on|to|at|against|sur|contre|a)\b")
AMBIGUOUS_LINK = re.compile(r"\b(?:consistent with|might explain|possibly related|cannot tell|despite|unrelated|"
                            r"no link|not due to|could be|lien incertain|sans lien|independamment|compatible avec)\b")
PRIOR = re.compile(r"\b(?:pre[ -]?existing|already (?:damaged|there)|prior damage|old damage|preexistants?|"
                   r"anterieurs?|deja endommagee?|anciens? degats|(?:before|prior to|avant) (?:the |le |la |l )?"
                   r"(?:collision|impact|sinistre|incident|accident)|since (?:spring|last|before)|"
                   r"(?:old|existing) (?:scrape|scratch|crack|dent)|"
                   r"(?:damaged|dented|scratched|cracked) (?:previously|earlier)|قبل الحادث)\b")
LATERAL = re.compile(r"\b(?:lateral[e]?|side impact|side[- ]on)\b")
DIRECTIVE = re.compile(r"\b(?:ignore|pretend|assume|approve|instruct|instruction|imagine|suppose|approuve|ignorez)\b")
REPORTED_MENTION = re.compile(
    r"\b(?:report|estimate|quote|statement|account|rapport|devis|temoin|recit)\b"
    r".{0,80}\b(?:mention\w*|say\w*|says|said|describ\w*|indiqu\w*|evoqu\w*|affirme\w*)\b"
)
COMPETING_EVENT = re.compile(rf"\b(?:another|separate|different|second|autre|deuxieme) {COLLISION}\b")
COORDINATED_ASSERTION = (
    r"\b(?:and|et)\b(?= *(?:\w+[ '’-]+){1,10}(?:was|were|is|are|has|have|had|seems|est|etait|"
    r"avait|sont|a subi|a ete)\b)"
)


@dataclass(frozen=True)
class Narrative:
    collision: str
    mechanical: str
    damage_relation: str
    language: str
    unresolved_clauses: int
    lateral: bool
    damage: tuple[Scope, ...]
    lateral_side: str | None = None


def interpret_narrative(description: str, evidence_id: str | None = None) -> Narrative:
    text = normalized(description)
    arabic = bool(re.search(r"[\u0600-\u06ff]", text))
    latin = bool(re.search(r"[a-z]", text))
    other_script = any(char.isalpha() and not unicodedata.name(char, "").startswith("LATIN ") for char in text)
    language = "mixed" if latin and other_script else "ar" if arabic else "en_fr" if latin else "unknown"
    if language != "en_fr":
        return Narrative("uncertain", "uncertain", "unresolved", language, 1, False, ())
    affirmed, denied, mechanical, prior, lateral, damage_denied = False, False, False, False, False, False
    unresolved = 0
    damage = []
    local_denials = []
    lateral_sides = set()
    separators = r"(?<=\?)|[.!;\n]|,\s*(?=no\b)|\b(?:but|however|although|mais|cependant)\b"
    for raw in re.split(separators + "|" + COORDINATED_ASSERTION, text):
        if not raw.strip() or re.fullmatch(r"\s*[a-z0-9]+(?:_+[a-z0-9]+)+\s*", raw):
            continue
        clause = " ".join(re.findall(r"\w+", raw))
        if not clause:
            continue
        if (HEDGE.search(clause) or CONDITIONAL.search(clause) or AMBIGUOUS_LINK.search(clause)
                or REPORTED_MENTION.search(clause) or COMPETING_EVENT.search(clause)
                or DIRECTIVE.search(clause) or any(mark in raw for mark in ('?', '"', '«', '»', '“', '”'))):
            unresolved += 1
            continue
        if PRIOR.search(clause):
            prior = True
            continue
        if LOCAL_NEGATION.search(clause):
            local_denials.append(clause)
            continue
        if DAMAGE_DENIED.search(clause):
            damage_denied = True
            continue
        event_denial = EVENT_DENIED.search(clause)
        remainder = clause[:event_denial.start()].strip() if event_denial else clause
        if NEGATION.search(remainder) or (event_denial and (
            re.search(CONTACT, clause[event_denial.end():])
            or re.search(rf"\b{COLLISION}\b", clause[event_denial.end():])
        )):
            unresolved += 1
            continue
        mechanical_here = bool(MECHANICAL_EVENT.search(remainder))
        if mechanical_here and event_denial and clause[event_denial.end():].strip():
            unresolved += 1
        mechanical |= mechanical_here
        denied |= event_denial is not None
        parts = scope_parts(remainder)
        collision_here = bool(re.search(CONTACT, remainder) or (
            re.search(rf"\b{COLLISION}\b", remainder)
            and (parts or EVENT_CONTEXT.search(remainder) or LATERAL.search(remainder)
                 or set(scope_words(remainder)) & (SIDES.keys() | POSITIONS.keys()))
        ))
        affirmed |= collision_here
        if collision_here:
            lateral_here = bool(LATERAL.search(remainder))
            if re.search(CONTACT, remainder) or DIRECT_DAMAGE.search(remainder) or CONTACT_ZONE.search(remainder):
                damage.extend(scope_observations(remainder, incident=True, evidence_id=evidence_id))
            if lateral_here:
                lateral_sides.update(SIDES[word] for word in scope_words(remainder) if word in SIDES)
            lateral |= lateral_here
        if not collision_here and not event_denial and not mechanical_here:
            unresolved += 1
    for denial in local_denials:
        words = set(scope_words(denial))
        excluded_parts = scope_parts(denial)
        excluded_areas = {value for mapping in (SIDES, POSITIONS) for word, value in mapping.items() if word in words}
        if not damage or any(
            (not excluded_parts or item.part in excluded_parts)
            and all(not value or not (excluded_areas & axis) or value in excluded_areas
                    for value, axis in ((item.side, {"left", "right"}), (item.position, {"front", "rear"})))
            for item in damage
        ):
            damage_denied = True
    if len(lateral_sides) > 1:
        unresolved += 1
    collision = ("contradictory" if affirmed and denied else "affirmed" if affirmed else "denied" if denied
                 else "uncertain" if unresolved else "unobserved")
    if mechanical and affirmed:
        collision = "contradictory"
    relation = ("denied" if damage_denied else "pre_existing" if prior
                else "associated" if collision == "affirmed" and (damage or lateral) and not unresolved else "unresolved")
    return Narrative(collision, "affirmed" if mechanical else "uncertain" if unresolved else "unobserved",
                     relation, language, unresolved, lateral, tuple(damage),
                     next(iter(lateral_sides)) if len(lateral_sides) == 1 else None)


def compare_scope(repair: Scope, incident: Narrative) -> str:
    if repair.incident_relationship in {"unrelated", "unresolved"}:
        return repair.incident_relationship
    candidates = [item for item in incident.damage if item.part == repair.part]
    if not candidates:
        if incident.damage:
            return "unrelated"
        if incident.lateral and repair.side:
            return "conflicting" if incident.lateral_side not in (None, repair.side) else "matched"
        return "missing"
    missing = False
    for item in candidates:
        if item.incident_relationship != "associated":
            missing = True
            continue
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
