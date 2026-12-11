import argparse
import json
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer


ROOT = Path(__file__).resolve().parents[1]


def result(name):
    path = ROOT / "results" / name
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def report(output):
    styles = getSampleStyleSheet()
    story = []

    def add(title, *paragraphs):
        story.append(Paragraph(escape(title), styles["Heading1" if story else "Title"]))
        for paragraph in paragraphs:
            story.extend((Paragraph(escape(paragraph), styles["BodyText"]), Spacer(1, 7)))

    holdout = result("extended-holdout.json")
    metrics = holdout["metrics"]
    execution = holdout["extraction_and_decision_seconds"]
    add("VeriClaim | Rapport technique", "Équipe Winners • HackShield Graduate Hackathon E2 • BRANCH_Winners",
        "Prototype local d'assurance automobile. Les dossiers et les polices du parcours de démonstration sont fictifs. "
        "La plateforme documente une recommandation vérifiable et préserve la décision du gestionnaire.")
    add("Architecture et sécurité",
        "Validation du dépôt → classification facultative → spécialistes déterministes en orchestration parallèle → "
        "EvidenceStore → recherche contractuelle et score de risque → audit de cohérence → arbitre isolé → "
        "validation des citations → décision ou revue → rapport et projet de lettre bilingue.",
        "L'arbitre reçoit une projection structurée qui exclut les pièces et transcriptions brutes. "
        "Les pièces sont contrôlées et vérifiées par empreinte. Les modèles optionnels sont exécutés localement, "
        "dans des workers limités. Le conseiller GGUF ne peut autoriser aucune décision et son résultat reste consultatif.",
        "Le risque de fraude reste explicable par ses signaux. Aucun jeu autorisé ne relie des labels de fraude confirmée "
        "aux observations validées par la chaîne. Le boosting n'est donc pas évalué comme un modèle de fraude.")
    add("Évaluation des décisions",
        "Les 139 cas historiques sont séparés des 200 nouveaux dossiers synthétiques. Les labels du nouveau jeu ont été "
        "définis par scénario et figés avant exécution. Les cas partagent des gabarits de dossiers et de polices.",
        f"Jeu figé: {holdout['dataset_sha256']}. Exactitude {metrics['accuracy']:.1%}. "
        f"Macro F1 {metrics['macro_f1']:.3f}. Décisions automatiques {metrics['automatic_decision_coverage']:.1%}; "
        f"précision des décisions automatiques {metrics['automatic_decision_accuracy']:.1%}. "
        f"Rappel de la revue {metrics['per_class']['human_review']['recall']:.1%}.",
        f"Vérification structurelle globale des citations {metrics['citation_validity_rate']:.1%}, "
        "avec les dossiers arrêtés hors domaine dans le dénominateur. Aucun refus ou accord automatique injustifié sur ces labels. "
        "190 sur 190 des dossiers disposant d'un EvidenceStore passent les contrôles structurels. "
        "Le support sémantique n'a pas fait l'objet d'un annotage indépendant sur les 200 dossiers.",
        f"Extraction et décision: moyenne {execution['mean']:.2f} s, médiane {execution['median']:.2f} s, "
        f"p95 {execution['p95']:.2f} s. "
        f"Estimation par dossier: {holdout['compute_estimate']['claim_eur']:.6f} EUR à 0,10 EUR/h. "
        f"Pic mémoire échantillonné de la chaîne: {holdout['memory_peak_bytes'] / 1024**2:.1f} Mio (somme des RSS).",
        "CLM-SYN-001 est orienté vers la revue sans paiement. Le devis de 1 850 EUR ne ventile pas la porte et l'aile. "
        "L'illustration synthétique et la déclaration ne justifient pas l'association de l'ensemble du devis à l'incident. "
        "Le contrôle de paiement distinct établit 675 EUR après rapprochement des lignes et franchise.",
        "CLM-SYN-002 est orienté vers la revue pour dossier incomplet. CLM-SYN-003 présente des signaux de montant "
        "et de chronologie et passe en revue fraude. CLM-SYN-004 est exclu par le contrat avec un risque de fraude non évalué. "
        "Trois des quatre issues officielles concordent avec le guide.")
    add("VehiDE | Détection et segmentation",
        "Source: VehiDE, Kaggle. Modèle YOLO11m-seg à 768 pixels, entraîné sans poids préentraînés, 60 époques. "
        "Version Kaggle 381009255, run 20261210-230255-03c269. Le bundle ONNX vérifié est fourni séparément sous réserve d'accès autorisé.",
        "Holdout de 2 322 images. mAP@50 / mAP@50–95: boîtes 41,8256 % / 26,0371 %, masques 37,4503 % / 19,9930 %. "
        "Précision boîtes 46,2045 %, rappel 34,9254 %. Seuil opérationnel 0,20. Parité ONNX vérifiée. "
        "Le seuil de réussite du développement n'a pas été atteint et 86 alertes de quasi-doublons subsistent.",
        "Ces mesures décrivent la détection visuelle. Les suggestions du modèle sont consultatives et une sortie vide ne "
        "renseigne pas à elle seule sur l'absence de dommage.")
    speech = result("whisper-synthetic.json")
    nli = result("zero-shot.json")
    advisor = result("advisor.json")
    details = []
    if speech:
        details.append(f"Whisper base, six extraits de synthèse vocale FR/EN: WER {speech['WER']:.1%}, "
                       f"CER {speech['CER']:.1%}, exactitude de l'assertion {speech['assertion_accuracy']:.1%}.")
    if nli:
        details.append(f"Classification de domaine: {nli['nli_successes']} inférences NLI complètes. "
                       f"Exactitude lexicale {nli['metrics']['baseline']['accuracy']:.1%}. "
                       f"Exactitude du parcours évalué {nli['metrics']['predicted']['accuracy']:.1%}.")
    if advisor:
        stats = advisor["decision_accuracy"]
        details.append(f"Conseiller GGUF sur {len(advisor['cases'])} exemples: "
                       f"issues proposées conformes aux labels {stats['standalone_advice']:.1%}, "
                       f"arbitre déterministe {stats['deterministic']:.1%}, parcours contrôlé {stats['controlled']:.1%}.")
        details.append("Statuts du conseiller: " + ", ".join(f"{status}: {count}" for status, count in advisor["advisor_status_counts"].items()))
    add("Extensions et périmètre", *(details or ["Consulter la documentation pour le statut de validation des modèles facultatifs."]),
        "Les six extraits vocaux servent à vérifier l'intégration. Les performances sur des appels réels, l'arabe, "
        "la robustesse aux accents et la validation indépendante des conclusions restent ouvertes. "
        "Aucune caractéristique de la voix ni la langue n'est utilisée comme indicateur de fraude.",
        "Les traces et l'API sont locales. L'export Langfuse exige une configuration et une commande explicites. "
        "Le rapport JSON, les projets PDF et les sources restent accessibles dans le portail opérationnel.")
    add("Reproduction et limites", "Source et commandes: README.md, FINAL_VERIFICATION.md et EXTENSIONS.md. "
        "Les données, tests et artefacts JSON officiels ou synthétiques sont versionnables. Les poids, photos autorisées, "
        "secrets et états locaux restent hors du paquet source.",
        "La preuve de couverture et le calcul restent limités à l'automobile et à l'euro. Le candidat est destiné à la "
        "démonstration locale. La validation experte et les conditions d'exploitation publique dépassent ce prototype.")
    SimpleDocTemplate(str(output), title="VeriClaim - Rapport technique", invariant=1).build(story)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    report(args.output)
