# VeriClaim Hackathon

VeriClaim est un prototype de tri et d'arbitrage de sinistres d'assurance. Le systeme recoit un dossier de sinistre automobile et produit une decision traceable, un score de risque de fraude et un projet de lettre.

Ce depot est le kit de depart des equipes. Il contient le sujet, le perimetre recommande, les contrats d'echange, un dossier de demonstration et la grille d'evaluation.

## Demarrage rapide

1. Lire [BRIEF.md](BRIEF.md), puis choisir un niveau d'ambition.
2. Prendre connaissance du contrat [contracts/evidence-store.schema.json](contracts/evidence-store.schema.json).
3. Executer la chaine sur [data/sample-claim](data/sample-claim/).
4. Mesurer le resultat avec [EVALUATION.md](EVALUATION.md).
5. Pour noter les equipes, suivre [EVALUATOR_GUIDE.md](EVALUATOR_GUIDE.md).
6. Completer [SUBMISSION.md](SUBMISSION.md) avant la soutenance.
7. Pour le workflow des branches et les acces directs, suivre [COLLABORATION.md](COLLABORATION.md).
8. Pour les resultats et metriques a fournir, suivre [RESULTS_EXPECTATIONS.md](RESULTS_EXPECTATIONS.md).

## Execution de la phase 1

Executez les commandes suivantes depuis la racine du depot avec Python 3.11 ou plus recent.

```powershell
python -m pip install -e ".[test]"
python -m vericlaim data/sample-claim/claim.json --official-fixtures
python -m vericlaim data/synthetic-dataset/claims.json --official-fixtures
python -m pytest
```

La commande produit un plan JSON par dossier. Elle normalise le formulaire et sa
police, verifie les pieces et prepare dans l'ordre les specialistes formulaire,
document et image. Elle indique les sources de chaque etape et les problemes
rencontres. Les dates suivent le format ISO et les montants sont des chaines
decimales a deux chiffres apres la virgule. Les montants acceptes vont de
0 a 999 999 999,99 EUR. `declared_policy` conserve les conditions declarees.
`policy_authority` distingue un registre verifie (`registry`), une police
synthetique de demonstration (`synthetic_fixture`), une police introuvable
(`unresolved`) et un conflit de conditions (`conflict`).

- `ready` indique que le dossier peut passer a l'etape suivante. Un specialiste
  est `unavailable` si aucune piece recevable ne lui est destinee.
- `degraded` indique qu'une partie du dossier reste exploitable malgre un
  probleme, par exemple une piece declaree manquante ou une police introuvable.
- `invalid_input` bloque la planification du dossier, par exemple si le
  formulaire est invalide ou qu'une piece sort de la racine autorisee. La
  commande renvoie le code 1 si au moins un dossier est bloque, sinon 0.

Pour les depots ordinaires, utilisez un repertoire dedie par dossier simple.
Dans un lot, les pieces du premier dossier sont sous `attachments/0/` a cote
du manifeste, celles du deuxieme sous `attachments/1/`, et ainsi de suite.
Chaque chemin declare est relatif au repertoire du dossier concerne.
`--root` definit la racine de lecture du manifeste et des pieces, sans
elargir les droits d'un dossier. Les repertoires de depot et leurs parents
doivent rester sous le controle de l'operateur. L'operateur fournit le registre
de confiance avec `--policies`, depuis un repertoire exterieur au depot.

`--official-fixtures` est reserve aux deux manifestes fournis avec le depot.
Il autorise le dossier partage `data/sample-claim/` et charge le registre
officiel pour les cas en lot. En mode ordinaire, une police declaree sans
correspondance dans le registre reste non verifiee.

Les formats reconnus sont le texte UTF-8, le PDF, le SVG, le PNG et le JPEG.
L'entree controle le chemin et le fichier ouvert, limite le lot a 100 dossiers
et chaque dossier a 20 pieces, et calcule le SHA-256 de chaque piece acceptee.
`read_verified_attachment` remet uniquement les octets d'une piece autorisee
pour le dossier et correspondant a cette empreinte. Le decodage complet reste
du ressort des specialistes. Les dossiers bloques conservent leur identifiant
et leur pointeur JSON des que ces informations sont disponibles.

`vericlaim.evidence` valide un EvidenceStore avec le schema officiel et rejette
les identifiants dupliques ainsi que les valeurs JSON non reproductibles.
`serialize_decision_store` verifie le dossier, les sources et les producteurs
autorises par le coordinateur. Il transmet les faits structures approuves
dans un export JSON immuable. Les textes bruts des specialistes et des
agregats restent dans le store interne. La CLI s'arrete a la planification.

Pour les futurs scripts d'entrainement, ciblez Python 3.11 ou 3.12 sur Kaggle
ou Colab. L'application principale conserve sa propre plage de compatibilite.

## Travail demande aux equipes

Construire un prototype qui transforme un dossier de sinistre automobile en decision exploitable et verifiable.

Le prototype doit au minimum :

- recevoir et valider un dossier de sinistre ;
- analyser au moins deux modalites, par exemple formulaire + image ou formulaire + document ;
- produire des conclusions structurees dans l'EvidenceStore ;
- rechercher les clauses pertinentes du contrat et citer les preuves utilisees ;
- calculer un score de risque de fraude avec des signaux explicables ;
- prendre une decision ou orienter le dossier vers une revue humaine ;
- gerer au moins un fichier manquant, une information contradictoire ou une sortie invalide ;
- fournir une demonstration, des tests et des mesures ;
- documenter les choix techniques, les limites, la latence et le cout estime.

Les equipes peuvent choisir le niveau de base, intermediaire ou avance decrit dans [BRIEF.md](BRIEF.md). Elles doivent privilegier une chaine complete et mesuree plutot qu'une couverture superficielle de toutes les modalites.

## Dataset principal recommande

Le projet recommande **VehiDE** pour l'analyse des dommages automobiles. Il contient environ 13 945 photos haute resolution et plus de 32 000 instances annotees. La page du dataset indique une licence Apache 2.0. Les instructions de telechargement reproductibles sont dans [data/vehide/README.md](data/vehide/README.md).

Les images ne sont pas incluses dans GitHub en raison de leur taille ; chaque equipe les telecharge localement.

Le pack de cas synthetiques inclut aussi des declarations, polices, clauses de contrat et resultats attendus pour tester le flux complet : [data/synthetic-dataset/README.md](data/synthetic-dataset/README.md).



## Principes non negociables

- Les donnees de demonstration sont synthetiques : ne jamais deposer de donnees personnelles reelles.
- L'arbitre ne lit que l'EvidenceStore, jamais les pieces brutes.
- Toute affirmation de decision doit citer un `evidence_id` existant.
- Une sortie invalide doit etre rejetee explicitement et rester observable.
- Les secrets restent dans un fichier `.env` local et ne sont jamais commites.

## Structure

```text
BRIEF.md                 Sujet et objectifs
ARCHITECTURE.md          Architecture cible et flux de demo
DATASETS.md              Donnees autorisees et regles de confidentialite
EVALUATION.md            Mesures et grille de notation
SUBMISSION.md            Checklist de rendu des equipes
EVALUATOR_GUIDE.md       Procedure de notation commune
contracts/               Contrats JSON de l'interface entre agents
data/sample-claim/       Dossier synthetique de demonstration
data/synthetic-dataset/  Cas, polices et contrat synthetiques
data/vehide/             Instructions pour le dataset image principal
```

## Services optionnels

Une implementation locale est acceptable. Les services suivants sont facultatifs : un fournisseur LLM, Supabase pour la persistance et Langfuse pour la tracabilite. Les equipes doivent documenter leurs choix et les limites de leur prototype.

## Licence des donnees

Chaque equipe doit verifier la licence des jeux de donnees externes utilises et l'indiquer dans sa presentation. Le dossier `data/sample-claim` est synthetique et fourni uniquement pour la demonstration.
