from io import BytesIO
from xml.sax.saxutils import escape


TEXT = {
    "en": {
        "draft": "Draft for review — fictional insurer",
        "title": "Claim correspondence", "claim": "Claim", "facts": "Reported facts",
        "reasons": "Verified reasons", "clauses": "Policy clauses cited", "proof": "Evidence references",
        "amounts": "Supported estimate", "next": "Next steps", "none": "None established.",
        "unavailable": "Evidence validation was incomplete. A reviewer must verify the file.",
        "covered": "Coverage recommendation", "not_covered": "Contractual exclusion",
        "human_review": "Referral for human review", "request_information": "Request for additional evidence",
        "steps": {
            "covered": "Verify the cited facts and amounts before issuing a settlement.",
            "not_covered": "Check the cited exclusion with the policy and the supporting evidence before sending.",
            "human_review": "A reviewer should resolve the cited discrepancies before a decision is issued.",
            "request_information": "A reviewer should identify the exact missing documents and confirm the request.",
        },
        "money": ("Quoted repairs", "Eligible repairs", "Deductible", "Estimated net"),
        "missing": "Evidence still needed", "source": "Original source wording",
    },
    "fr": {
        "draft": "Projet à valider — assureur fictif",
        "title": "Courrier relatif au sinistre", "claim": "Dossier", "facts": "Faits déclarés",
        "reasons": "Motifs vérifiés", "clauses": "Clauses contractuelles citées", "proof": "Références des preuves",
        "amounts": "Estimation justifiée", "next": "Prochaines étapes", "none": "Aucun élément établi.",
        "unavailable": "La validation des preuves est incomplète. Un gestionnaire doit vérifier le dossier.",
        "covered": "Recommandation de prise en charge", "not_covered": "Exclusion contractuelle",
        "human_review": "Transmission à un gestionnaire", "request_information": "Demande de pièces complémentaires",
        "steps": {
            "covered": "Vérifier les preuves et les montants avant toute proposition de règlement.",
            "not_covered": "Vérifier la clause d’exclusion et les preuves citées avant tout envoi.",
            "human_review": "Un gestionnaire doit lever les contradictions citées avant toute décision.",
            "request_information": "Un gestionnaire doit préciser les pièces manquantes et valider la demande.",
        },
        "money": ("Devis documenté", "Réparations éligibles", "Franchise", "Estimation nette"),
        "missing": "Éléments à compléter", "source": "Texte de la source",
    },
}
AMOUNTS = ("documented_repair_cents", "eligible_repair_cents", "deductible_cents", "estimated_net_after_deductible_cents")
MISSING = {
    "missing_relevant_estimate": ("A repair estimate linked to the incident.", "Un devis reliant les réparations au sinistre."),
    "missing_estimate_date": ("The date of the repair estimate.", "La date du devis."),
    "document_extraction_incomplete": ("Readable copies of the affected documents.", "Des copies lisibles des pièces concernées."),
    "quote_declared_scope_unpriced": ("Prices for the complete repair scope.", "Le prix de chaque réparation déclarée."),
    "quote_priced_component_unlisted": ("A quote reconciling all priced components.", "Un devis rapprochant les pièces déclarées et facturées."),
}
REASONS_FR = {
    "collision_covered": "La collision établie est survenue pendant la période assurée et les justificatifs de réparation concordent.",
    "estimate_less_deductible": "L’estimation nette correspond au montant éligible diminué de la franchise enregistrée.",
    "event_support_unverified": "La déclaration ne permet pas d’établir le fait nécessaire à une décision automatique.",
    "collision_policy_in_force": "Le contrat prévoit la garantie collision et était en vigueur à la date déclarée.",
    "mechanical_exclusion": "La panne mécanique déclarée, sans collision assurée, relève de l’exclusion citée.",
    "outside_policy_period": "La date déclarée de la collision est hors de la période assurée.",
    "collision_coverage_absent": "Les garanties enregistrées ne comprennent pas les dommages par collision.",
    "contract_applicability_unresolved": "La version du contrat ou une condition obligatoire reste à vérifier.",
    "unsupported_policy_rule": "Une clause obligatoire de cette version nécessite une interprétation humaine.",
    "exclusion_conditions_unverified": "Les faits nécessaires pour appliquer l’exclusion sont incomplets.",
    "elevated_fraud_indicators": "Les indicateurs vérifiés atteignent le seuil de revue.",
    "contradictory_evidence": "Les preuves contiennent une contradiction importante.",
    "incomplete_evidence": "Un justificatif ou une comparaison nécessaire reste à vérifier.",
    "fraud_assessment_incomplete": "Les preuves disponibles ne permettent pas de terminer l’évaluation du risque.",
    "repair_amount_unverified": "Aucun montant de réparation unique et justifié n’a pu être rapproché de la déclaration.",
}


def letter_sections(audit: dict, language: str) -> list[tuple[str, list[str]]]:
    if language not in TEXT:
        raise ValueError("Choose en or fr for the draft.")
    words = TEXT[language]
    decision = audit["automated_decision"]
    valid = decision["citation_validation"] == "valid"
    outcome = decision["outcome"] if valid else "human_review"
    latest = (audit.get("review_history") or [{}])[-1]
    if outcome == "human_review" and latest.get("outcome") == "request_information":
        outcome = "request_information"
    rows = {row["evidence_id"]: row for row in (audit.get("validated_evidence_store") or {}).get("evidences", [])
            if row.get("claim_id") == audit["claim_id"]}
    reasons = []
    cited = set()
    if valid:
        for reason in decision["reasons"]:
            refs = reason["evidence_ids"]
            if refs and all(ref in rows for ref in refs):
                description = REASONS_FR.get(reason["code"], reason["explanation"]) if language == "fr" else reason["explanation"]
                reasons.append(description + " [" + ", ".join(refs) + "]")
                cited.update(refs)
    facts = []
    clauses = []
    for ref, row in rows.items():
        if ref not in cited:
            continue
        attrs = row["attributes"]
        if row["source_type"] == "form":
            facts.extend(f"{attrs[key]} [{ref}]" for key in ("incident_description", "incident_date") if key in attrs)
        if row["source_type"] == "contract" and attrs.get("clause_id"):
            clauses.append(f"{attrs['clause_id']} [{ref}] — {attrs['clause_text']}")
    values = decision.get("amounts") if valid and outcome == "covered" and reasons else None
    financial = []
    if values and values.get("currency") == "EUR" and all(type(values.get(key)) is int and values[key] >= 0 for key in AMOUNTS):
        for title, key in zip(words["money"], AMOUNTS):
            major, minor = divmod(values[key], 100)
            separator = "," if language == "fr" else "."
            financial.append(f"{title}: {major}{separator}{minor:02d} EUR")
    needed = [MISSING[code][language == "fr"] for code in dict.fromkeys(
        issue["code"] for issue in decision["unresolved_issues"] if issue.get("material")
    ) if code in MISSING]
    return [
        (words["title"], [words["draft"], f"{words['claim']}: {audit['claim_id']}", words[outcome]]),
        (words["facts"], facts or [words["none"]]),
        (words["reasons"], reasons or [words["unavailable"]]),
        (words["clauses"], clauses or [words["none"]]),
        (words["proof"], [f"{ref} — {rows[ref]['source_ref']}" for ref in sorted(cited)] or [words["none"]]),
        (words["amounts"], financial or [words["none"]]),
        (words["missing"], needed or [words["none"]]),
        (words["next"], [words["steps"][outcome]]),
    ]


def settlement_pdf(audit: dict, language: str) -> bytes:
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    buffer = BytesIO()
    styles = getSampleStyleSheet()
    story = []
    for index, (heading, paragraphs) in enumerate(letter_sections(audit, language)):
        story.append(Paragraph(escape(heading), styles["Title" if index == 0 else "Heading2"]))
        for paragraph in paragraphs:
            story.extend((Paragraph(escape(paragraph), styles["BodyText"]), Spacer(1, 5)))
    SimpleDocTemplate(buffer, title="VeriClaim correspondence", invariant=1).build(story)
    return buffer.getvalue()
