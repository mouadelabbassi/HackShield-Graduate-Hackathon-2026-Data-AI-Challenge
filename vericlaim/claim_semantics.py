import re
import unicodedata
from dataclasses import dataclass
from datetime import date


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


COLLISION = r"(?:collision|choc|impact|accrochage|accident|heurt)"
CONTACT = r"(?:hit|struck|rolled into|crashed into|collided with|a heurte|a percute)"
DAMAGE_VERB = r"(?:damaged|dented|affected|cracked|scratched|bent|abime|endommage|enfonce|raye)"
ARTICLE = r"(?:(?:the|a|an|my|our|this|le|la|les|l|un|une|des|mon|ma|notre|ce|cette) )?"
ZONE = r"(?:front|rear|left|right|avant|arriere|gauche|droite)"
PART = r"(?:" + "|".join(PARTS) + r")"
PANEL = rf"{ARTICLE}(?:(?:passenger|driver s) )?(?:{ZONE} ){{0,2}}{PART}(?: {ZONE}){{0,2}}"
PANELS = rf"{PANEL}(?: (?:and|et) {PANEL}){{0,5}}"
OBJECT = (rf"(?:{PANELS}|{ARTICLE}(?:(?:concrete|metal|delivery|shopping|de livraison) )?"
          r"(?:barrier|bollard|post|pole|gate|wall|van|car|truck|trailer|cart|trolley|bicycle|"
          r"vehicle|cyclist|driver|voiture|vehicule|borne|poteau|mur|portail|chariot|camionnette|camion|velo|"
          r"cycliste|conducteur|conductrice))")
SUBJECT = rf"(?:i|we|it|je|nous|il|elle|{OBJECT})"
EVENT = rf"{ARTICLE}(?:(?:{ZONE}|lateral|side) )?{COLLISION}(?: (?:lateral[e]?|{ZONE})){{0,2}}"
LOCATION = rf"(?:(?:on|to|at|against|sur|contre|a) (?:{PANELS}|{ARTICLE}(?:{ZONE} side|cote {ZONE}))|a {ZONE})"
CIRCUMSTANCE = (r"(?:while (?:parking|reversing|driving)|at low speed|during the swerve|"
                r"a faible vitesse|pendant le stationnement|lors d une manoeuvre de stationnement|"
                r"en (?:stationnant|reculant))")
OCCURRENCE = r"(?:occurred|happened|took place|a eu lieu|est survenu[e]?|s est produit[e]?)"
MECHANICAL_EVENT = re.compile(
    rf"{ARTICLE}(?:(?:panne (?:mecanique|du moteur))(?: est survenue)?|(?:engine|mechanical) "
    r"(?:failure|failed|breakdown)|moteur (?:est tombe en panne|a lache))"
)
DEPENDENT_MECHANICAL_EVENT = re.compile(
    rf"(.+?) (?:after|following|apres) {EVENT}"
)
NOMINAL_EVENT = re.compile(
    rf"(?:(?:there was|il y a eu) {EVENT}(?: {LOCATION})?(?: {CIRCUMSTANCE})?|"
    rf"{EVENT}(?: {LOCATION})?(?: {OCCURRENCE})?(?: {CIRCUMSTANCE})?)"
)
ACTIVE_CONTACT = re.compile(rf"(?:{SUBJECT} )?{CONTACT} (?P<target>{OBJECT})(?: {CIRCUMSTANCE})?")
PASSIVE_CONTACT = re.compile(rf"(?P<target>{OBJECT}) (?:was struck|a ete heurte[e]?)(?: {CIRCUMSTANCE})?")
ACTIVE_DAMAGE = re.compile(rf"{EVENT} (?:directly |a )?{DAMAGE_VERB} (?P<target>{PANELS})")
PASSIVE_DAMAGE = re.compile(
    rf"(?P<target>{PANELS}) (?:was|were|a ete|ont ete) {DAMAGE_VERB}(?:e|s|es)? "
    rf"(?:in|by|during|par|dans|lors de) {EVENT}"
)
DAMAGE_TYPE_PHRASES = {
    "broken_light": r"broken (?:light|lamp)|feu casse|phare casse",
    "missing_component": r"missing component|composant manquant|piece manquante",
    "dent": r"dent|bosse",
    "tear": r"tear|dechirure",
    "hole": r"hole|trou",
    "paint_scratch": r"paint scratch|rayure (?:de|sur la) peinture",
    "broken_glass": r"broken glass|vitre brisee|verre brise",
}
CAUSED_DAMAGE = re.compile(
    rf"{EVENT} (?:caused|a cause|a provoque) {ARTICLE}"
    rf"(?P<appearance>{'|'.join(DAMAGE_TYPE_PHRASES.values())}) (?:on|to|sur|a) (?P<target>{PANELS})"
)
ISO_DATE = r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
EVENT_DATE_PREFIX = re.compile(rf"(?:on|le) ({ISO_DATE}) ")
EVENT_DATE_SUFFIX = re.compile(rf" (?:on|le) ({ISO_DATE})$")
HISTORICAL_EVENT = re.compile(
    rf"\b(?:(?:previous|prior|past|earlier|old|ancien(?:ne)?|precedent[e]?) {COLLISION}|"
    rf"{COLLISION} (?:precedent[e]?|anterieur[e]?|ancien(?:ne)?)|"
    r"last (?:year|month|week)|(?:year|month|week)s? ago|l an dernier|"
    r"(?:l annee|le mois|la semaine) dernier[e]?|il y a (?:\w+ ){1,3}(?:ans?|mois|semaines?))\b"
)
AVOIDED_EVENT = re.compile(
    rf"\b(?:(?:avoid(?:ed|ing)?|avert(?:ed|ing)?|evit(?:er|e|ee))\b.{{0,55}}\b{COLLISION}|"
    rf"{COLLISION}\b.{{0,65}}\b(?:was avoided|was averted|a ete evit(?:e|ee)))\b"
)
NEGATED_OCCURRENCE = (
    rf"(?:no {COLLISION} (?:occurred|happened|took place)|"
    rf"aucun[e]? {COLLISION} (?:n a eu lieu|ne s est produit[e]?|n est survenu[e]?)|"
    rf"{ARTICLE}{COLLISION} (?:did not|didn t|never|n a pas|ne s est pas|n est pas) "
    rf"(?:occur|happen|eu lieu|produit[e]?|survenu[e]?))"
)
EVENT_DENIED = re.compile(
    rf"(?:{NEGATED_OCCURRENCE}|(?:there was )?no {COLLISION}|"
    rf"there (?:was not|wasn t) (?:a|any) {COLLISION}|"
    rf"(?:il n y a pas eu de|il n y a eu aucun[e]?|aucun[e]?|pas de) {COLLISION})"
)
SCOPED_EVENT_DENIAL = re.compile(rf"{EVENT_DENIED.pattern} (?:{LOCATION}|at the scene|sur les lieux)")
MECHANICAL_WITHOUT_COLLISION = re.compile(
    rf"(?P<failure>{MECHANICAL_EVENT.pattern}) "
    rf"(?:without(?: any| a)?|with no|sans(?: aucun[e]?| un[e]?)?) {COLLISION}"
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
    assertion: str = "unverified"
    asserted_date: str | None = None
    reported_damage_types: tuple[str, ...] = ()


def event_date(clause: str) -> tuple[str, str | None]:
    prefix = EVENT_DATE_PREFIX.match(clause)
    suffix = EVENT_DATE_SUFFIX.search(clause)
    if prefix and suffix:
        return clause, None
    mark = prefix or suffix
    if mark:
        try:
            value = date.fromisoformat(mark[1]).isoformat()
        except ValueError:
            return clause, None
        return (clause[mark.end():] if prefix else clause[:mark.start()]), value
    return clause, None


def collision_assertion(clause: str) -> tuple[str, str, str | None]:
    for pattern in (CAUSED_DAMAGE, ACTIVE_DAMAGE, PASSIVE_DAMAGE, ACTIVE_CONTACT, PASSIVE_CONTACT):
        match = pattern.fullmatch(clause)
        if match:
            appearance = match.groupdict().get("appearance")
            kind = None
            if appearance:
                kind = next(key for key, phrase in DAMAGE_TYPE_PHRASES.items() if re.fullmatch(phrase, appearance))
            elif pattern in (ACTIVE_DAMAGE, PASSIVE_DAMAGE) and re.search(r"\b(?:dented|enfonce[e]?s?)\b", clause):
                kind = "dent"
            target = match["target"]
            if kind == "dent" and pattern in (ACTIVE_DAMAGE, PASSIVE_DAMAGE):
                target += " dent"
            return "direct", target, kind
    if NOMINAL_EVENT.fullmatch(clause):
        location = re.search(LOCATION, clause)
        if location or re.search(OCCURRENCE + "|" + CIRCUMSTANCE, clause) or (
            clause.startswith(("there was ", "il y a eu "))
        ):
            return "event_summary", location[0] if location else "", None
    return "unverified", "", None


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
    dates = set()
    kinds = set()
    assertions = set()
    affirmation_count = 0
    historical = False
    near_miss = False
    separators = r"(?<=\?)|[.!;\n]|,\s*(?=no\b)|\b(?:but|however|although|mais|cependant)\b"
    for raw in re.split(separators + "|" + COORDINATED_ASSERTION, text):
        if not raw.strip() or re.fullmatch(r"\s*[a-z0-9]+(?:_+[a-z0-9]+)+\s*", raw):
            continue
        clause = " ".join(re.findall(ISO_DATE + r"|\w+", re.sub(r"\bpare[ -](chocs|brise)\b", r"pare\1", raw)))
        if not clause:
            continue
        if HISTORICAL_EVENT.search(clause):
            historical = True
            unresolved += 1
            continue
        if AVOIDED_EVENT.search(clause):
            near_miss = True
            unresolved += 1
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
        remainder, explicit_date = event_date(clause)
        if SCOPED_EVENT_DENIAL.fullmatch(remainder):
            denied = True
            unresolved += 1
            continue
        combined = MECHANICAL_WITHOUT_COLLISION.fullmatch(remainder)
        event_denial = bool(combined or EVENT_DENIED.fullmatch(remainder))
        if combined:
            remainder = combined["failure"]
        elif event_denial:
            remainder = ""
        elif NEGATION.search(remainder):
            unresolved += 1
            continue
        dependent = DEPENDENT_MECHANICAL_EVENT.fullmatch(remainder)
        if dependent and MECHANICAL_EVENT.fullmatch(dependent[1]):
            affirmed = mechanical = True
            unresolved += 1
            continue
        mechanical_here = bool(MECHANICAL_EVENT.fullmatch(remainder))
        mechanical |= mechanical_here
        denied |= event_denial
        assertion, target, kind = collision_assertion(remainder)
        collision_here = assertion != "unverified"
        if explicit_date and (collision_here or mechanical_here or event_denial):
            dates.add(explicit_date)
        affirmed |= collision_here
        if collision_here:
            lateral_here = bool(LATERAL.search(remainder))
            assertions.add(assertion)
            affirmation_count += 1
            damage.extend(scope_observations(target, incident=True, evidence_id=evidence_id))
            if kind:
                kinds.add(kind)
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
    if len(lateral_sides) > 1 or len(dates) > 1 or affirmation_count > 1:
        unresolved += 1
    collision = ("contradictory" if affirmed and denied else "affirmed" if affirmed else "denied" if denied
                 else "uncertain" if unresolved else "unobserved")
    if mechanical and affirmed:
        collision = "contradictory"
    relation = ("denied" if damage_denied else "pre_existing" if prior or historical
                else "associated" if collision == "affirmed" and damage and not unresolved else "unresolved")
    return Narrative(collision, "affirmed" if mechanical else "uncertain" if unresolved else "unobserved",
                     relation, language, unresolved, lateral, tuple(damage),
                     next(iter(lateral_sides)) if len(lateral_sides) == 1 else None,
                     "historical" if historical else "near_miss" if near_miss else
                     "direct" if "direct" in assertions else "event_summary" if assertions else
                     "mechanical" if mechanical else "unverified",
                     next(iter(dates)) if len(dates) == 1 else None, tuple(sorted(kinds)))


def compare_scope(repair: Scope, incident: Narrative) -> str:
    if repair.incident_relationship in {"unrelated", "unresolved"}:
        return repair.incident_relationship
    candidates = [item for item in incident.damage if item.part == repair.part]
    if not candidates:
        if incident.damage:
            return "unrelated"
        if incident.lateral_side and repair.side and incident.lateral_side != repair.side:
            return "conflicting"
        return "missing"
    missing = False
    for item in candidates:
        if item.incident_relationship != "associated":
            missing = True
            continue
        pairs = ((item.side, repair.side), (item.position, repair.position), (item.damage_type, repair.damage_type))
        if any(expected and actual and expected != actual for expected, actual in pairs):
            continue
        if item.side != repair.side or item.position != repair.position or (item.damage_type and not repair.damage_type):
            missing = True
        elif (item.side and repair.side) or (item.position and repair.position) or (item.damage_type and repair.damage_type):
            return "matched"
        else:
            missing = True
    return "missing" if missing else "conflicting"
