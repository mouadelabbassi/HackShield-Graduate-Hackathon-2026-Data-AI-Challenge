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
python -m vericlaim data/sample-claim/claim.json --official-fixtures --plan-only
python -m vericlaim data/synthetic-dataset/claims.json --official-fixtures --plan-only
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
agregats restent dans le store interne. L'option `--plan-only` s'arrete a la planification.

Pour les futurs scripts d'entrainement, ciblez Python 3.11 ou 3.12 sur Kaggle
ou Colab. L'application principale conserve sa propre plage de compatibilite.

## Execution de la phase 2

La commande par defaut execute les specialistes dans l'ordre formulaire,
document, image. Chaque piece est relue et son SHA-256 verifie avant extraction.

```powershell
python -m vericlaim data/sample-claim/claim.json --official-fixtures --evidence-only
python -m vericlaim data/synthetic-dataset/claims.json --official-fixtures --evidence-only
python -m pytest
```

Le bloc `execution` du JSON affiche le statut des specialistes et le
`evidence_store_draft`. Le brouillon contient les preuves validees selon la partie
`evidences` du schema officiel. Le coordinateur attribue l'identifiant, le dossier,
le producteur et le localisateur de chaque preuve. Les valeurs sont comparees
aux lignes lues ou aux observations du decodage de la piece verifiee. Les
documents et images portent aussi le SHA-256 de la piece. L'identifiant tient
compte du contenu de l'observation et de cette empreinte. Les exportations
destinees a la decision conservent la methode, la base de confiance et le
producteur approuves. Les valeurs contradictoires sont
conservees avec leurs sources. Le brouillon attend le score de fraude et
l'audit de coherence avant de devenir un EvidenceStore final.

- Le formulaire fournit des pointeurs JSON vers les champs declares. Les TXT
  et PDF recherchables fournissent des champs etiquetes et des references de
  ligne ou de page et ligne d'extraction. Une confiance de `1.0` avec la base
  `literal_observation` caracterise une lecture directe, sans evaluer la veracite.
- Les scans et les pages mixtes dont le texte natif ne fournit pas tous les
  champs principaux peuvent passer par l'OCR local. Les lignes OCR ont un
  localisateur distinct des lignes de texte natif. Installez l'extra
  `ocr` et mettez Tesseract et ses langues dans le `PATH` de l'operateur.
  Activez l'option `--ocr` et indiquez au besoin `--ocr-language fra+eng`.
  Le score OCR est le minimum des scores de mots pour la ligne citee.
- Les SVG officiels produisent des observations de metadonnees etiquetees.
  La structure des JPEG et PNG est controlee avant decodage, notamment la
  fin du fichier et les sommes de controle des blocs PNG. Les images sont
  orientees, converties en RGB et redimensionnees
  au besoin. En l'absence de detecteur, la sortie expose seulement la geometrie
  et l'etat `model_unavailable`. Une piece illisible ou un specialiste en echec
  laisse les autres preuves disponibles.

### Limites des processus de traitement

Le decodage PDF et raster, l'OCR et le detecteur s'executent dans des processus
separes. Les valeurs par defaut de `WorkerLimits` sont 25 secondes murales,
15 secondes CPU, 768 Mio de memoire et 256 Kio de reponse JSON par piece.
Le parent lit la reponse dans une zone partagee de taille fixe. Le TXT borne
et les seules metadonnees SVG des fixtures officielles restent dans le parent.

- Sur Windows, un Job Object impose un budget CPU utilisateur et une limite
  de memoire engagee a l'ensemble du groupe. Il autorise le processus de
  travail et un processus auxiliaire pour l'OCR. La fermeture du Job termine
  ses processus. Une politique hote qui interdit l'affectation au Job rend
  le traitement indisponible.
- Sur Linux, les limites CPU, d'espace d'adressage et de taille de fichier
  sont appliquees par processus et heritees par ses enfants. Le parent
  termine le groupe de processus a la sortie. Les limites Linux ne constituent
  pas un quota agrege ou une restriction de creation de processus.
- Sur les autres plateformes, les traitements qui exigent ces limites sont
  declares indisponibles. Les limites ne couvrent pas la memoire GPU ni les
  droits d'acces aux fichiers et au reseau. Un service qui accepte des depots
  hostiles a besoin de frontieres supplementaires au niveau de l'hote.

### Interface du futur detecteur VehiDE

Le protocole `DamageDetector` dans
[specialists/image.py](vericlaim/specialists/image.py) expose `model_id`,
`revision` et `predict(image) -> list[DamageDetection]`. L'orchestrateur
recoit l'adaptateur avec `execute_plan(..., detector=...)`. L'image d'entree
est un objet Pillow RGB, oriente selon EXIF, sans metadonnees, dont le plus long
cote mesure au maximum 1 600 pixels. L'adaptateur applique ses transformations
de modele et remappe ses boites vers cette image d'entree.

Chaque resultat contient un label stable en minuscules, un score effectif du
modele entre 0 et 1 et une boite `(x_min, y_min, x_max, y_max)` en pixels.
L'origine est le coin superieur gauche. Les boites doivent etre dans l'image
et de surface positive. Retournez au plus 100 resultats. Un resultat vide
indique une inference sans detection retenue. Un modele indisponible leve
`DetectorUnavailable`. Un resultat par image indique `completed` avec le nombre
de detections, y compris zero, `inference_failed` ou `invalid_output`. Il
conserve la revision connue sans produire de constat de dommage en cas d'echec.
L'adaptateur fourni au processus de travail doit etre importable et
serialisable avec `spawn`. Chargez les poids dans ce processus a partir d'une
configuration legere. Ajustez `WorkerLimits` aux besoins d'inference mesures.
Le modele et sa table de classes doivent etre
versionnes avec les poids, leur empreinte, les transformations et les seuils.
Le choix CPU ou GPU appartient a l'adaptateur, avec les dependances de
l'entrainement separees de l'application.

## Execution de la phase 3

```powershell
python -m vericlaim data/sample-claim/claim.json --official-fixtures --analysis-only
python -m vericlaim data/synthetic-dataset/claims.json --official-fixtures --analysis-only
python -m pytest
```

Le coordinateur conserve le brouillon de la phase 2 sous `execution`. Il
compare les observations, consulte le contrat admissible, calcule les
signaux de fraude et termine l'audit de coherence. La sortie
`analysis.validated_evidence_store` respecte le schema officiel et conserve
les clauses exactes, leurs versions, les sources et les preuves citees.
`analysis.decision_context` est la projection structuree destinee a l'arbitre.
Le coordinateur recalcule les analyses et controle le catalogue et les preuves
autorisees avant la projection. Les descriptions, les textes de clauses, les
noms de fichiers et les reperes bruts restent dans le dossier d'audit. Le
contexte garde des references opaques et les `evidence_id` pour relier chaque
constat a sa source. Utilisez `--analysis-only` pour arreter le flux apres ces
controles.

### Contrats et recherche

Le mode officiel utilise le contrat fourni. Les polices synthetiques sans
numero de version portent l'empreinte des conditions effectivement lues.
Hors de ce mode, le registre fourni par l'operateur doit indiquer
`policy_version`. L'option `--contract-catalog` accepte un JSON hors du
repertoire de depot, comme le registre des polices. Chaque ligne autorisee
lie la police et sa version a un fichier Markdown, son SHA-256 et les
clauses annotees par l'operateur. Les chemins de documents sont relatifs au
catalogue. Les clauses non annotees et les conflits entre clauses d'un meme
type restent explicites. Le systeme ne tranche pas la preseance des avenants.

```json
{
  "policies": [
    {
      "policy_id": "identifiant-du-registre",
      "policy_version": "version-du-registre",
      "contract_path": "conditions-auto.md",
      "sha256": "<empreinte SHA-256 exacte du fichier>",
      "clause_topics": {
        "C-01": "collision_coverage",
        "C-03": "evidence_requirement",
        "C-05": "deductible"
      },
      "supplemental_clause_topics": {
        "S-01": "collision_coverage"
      }
    }
  ]
}
```

Les types pris en charge sont `collision_coverage`, `mechanical_exclusion`,
`evidence_requirement`, `fraud_review` et `deductible`. Le coordinateur lie
chaque type obligatoire applicable a un identifiant unique de la bonne edition,
sans score de recherche. Le registre fournit des preuves distinctes pour les
dates d'effet, la couverture et le montant exact de la franchise. Une edition
absente, une exigence sans liaison, des liaisons concurrentes ou des conditions
non prises en charge donnent une applicabilite non resolue.

`--retrieval-engine auto` privilegie E5 multilingue pour les passages
supplementaires approuves si le modele verifie est disponible, avec repli
sur BM25. `lexical` impose BM25 et `hybrid` combine les rangs. Le filtrage,
le seuil E5 et la limite de trois resultats s'appliquent a la recherche
supplementaire. Les scores de classement restent distincts de la confiance
de lecture et de l'applicabilite du contrat.

Installez `.[semantic]` pour le candidat semantique. Placez
`tokenizer.json` et `onnx/model_quantized.onnx` dans un repertoire local
hors Git avec les noms `tokenizer.json` et `model_quantized.onnx`. La revision
et les empreintes sont verifiees par le code. Les vecteurs sont calcules
localement et les dossiers ne sont pas transmis a un service externe.
[Revision du modele E5 quantifie](https://huggingface.co/Xenova/multilingual-e5-small/tree/761b726dd34fb83930e26aab4e9ac3899aa1fa78)

```powershell
python -m vericlaim.retrieval_benchmark --embedding-model "<repertoire local>"
python -m vericlaim.retrieval_benchmark
```

Le banc [hors developpement](evaluation/heldout_contract_queries.json) comporte
18 requetes, six cas sans passage supplementaire pertinent et trois editions
francaises. Il mesure les liaisons obligatoires, les abstentions attendues,
le rappel, le MRR, les faux resultats et la latence. Il evalue les requetes
annotees et les gabarits de production avec les memes filtres d'edition, de
type et de classement. Les annotations sont redigees pour cette evaluation
et la petite taille limite la generalisation. Le jeu de developpement initial
reste disponible via `--queries evaluation/contract_queries.json`.

### Fraude et coherence

Les poids et seuils sont lisibles dans `vericlaim/fraud.py` et configurables
avec un JSON de confiance fourni par `--fraud-config`. L'audit du score
detaille les dimensions evaluees et non evaluees, les poids, les contributions
et les references. Le schema officiel exige un total numerique des signaux.
Le contexte de decision expose `score: null` quand le risque demeure inconnu.
Les points evalues restent des indicateurs regles, sans probabilite calibree.

La reutilisation potentielle compare les SHA-256 des documents verifies dans
le lot courant. Les fichiers partages entre dossiers synthetiques et les
empreintes identiques non corroborees produisent des avis sans points. La
ponderation exige des devis pertinents et des dates distinctes corroborees
par des pieces separees dans les deux dossiers. L'audit distingue les
contradictions, les pieces manquantes ou sans rapport et les observations
incertaines, dont les devis concurrents. Les metadonnees SVG restent des illustrations.
Les boites d'un detecteur sans zone explicite ne permettent pas de deduire
le cote du vehicule.

## Execution de la phase 4

```powershell
python -m vericlaim data/sample-claim/claim.json --official-fixtures
python -m vericlaim data/synthetic-dataset/claims.json --official-fixtures
python -m pytest -p no:cacheprovider -ra
python evaluation/evaluate_decisions.py --runs 3
```

Le rapport `decision` renvoie `covered`, `not_covered` ou `human_review`. Il
fournit les motifs, les clauses et leurs editions, les preuves citees, les
contributions de risque et les elements qui restent a verifier. `route`
indique `automatic`, `human_review` ou `fraud_review`. Le champ
`decision_confidence` vaut `established` pour une decision automatique dont
les premisses ont ete verifiees, `insufficient` lorsque les preuves imposent
une revue, ou `unverified` apres un echec des controles ou du processus.
Cette mesure categorielle est distincte des scores des modeles et des
probabilites calibrees. Les clauses
liees du catalogue portent `used_in_decision` si un motif les cite. Le banc
d'evaluation verifie tous les identifiants de dossier a chaque execution et
rapporte chaque execution des cas de developpement, des 18 cas publies, des
22 cas d'audit et du nouveau jeu synthetique. Une repetition non deterministe
ou une decision automatique sans soutien attendu fait echouer l'evaluation.
Les etiquettes restent dans l'evaluateur. Le taux de soutien semantique
combine les citations et les resultats attendus, y compris le sous-total
quand il est annote. Le traitement fonctionne localement.

Le coordinateur transmet une copie JSON immuable du contexte valide par
l'entree standard d'un processus Python isole. Le processus travaille sur une
structure en lecture seule. Il ne recoit aucun chemin vers les pieces ni
texte libre. Le coordinateur verifie l'empreinte de l'analyse validee et
de la projection complete avant le lancement. La lecture de la reponse est
bornee a 64 Kio, le delai est de cinq secondes et un crochet d'audit bloque les ouvertures de fichiers et les
interfaces reseau ordinaires apres le demarrage. Cette frontiere applique le
principe de l'arbitre aveugle pour le code deterministe fourni. Elle ne
constitue pas un bac a sable systeme pour du code natif ou des extensions.

Le coordinateur recalcule la proposition admissible et verifie la propriete,
la source, l'edition et les faits soutenant chaque citation. Une proposition
invalide ou un processus indisponible entraine une revue humaine explicite.
Les contradictions materielles passent en revue. Une exclusion valide peut
s'appliquer meme si le risque reste inconnu. Le recit distingue affirmation,
negation, incertitude, contradiction et dommage anterieur. Les regles de
decision automatique couvrent des formulations reconnues en francais et en
anglais. Les recits arabes ou mixtes restent prudents et passent en revue.
Le rapprochement conserve la piece, le cote, la position, l'operation et le
montant avec la preuve source. Un devis global doit porter sur la zone
justifiee. Les devis mixtes utilisent des lignes `Repair item: operation |
montant EUR` ou `Poste de reparation: operation | montant EUR`, dont la somme
est rapprochee du total. La franchise s'applique au seul sous-total eligible.
La recherche de similarite E5 reste separee de cette verification.

```powershell
python -m evaluation.narrative_semantics_benchmark --embedding-model "<repertoire local>"
```

Pour une edition operateur, `clause_decision_rules` associe les identifiants
des clauses obligatoires aux regles executees ci-dessous. Verifiez la
semantique de chaque clause et la version du contrat avant de l'approuver.
Une clause peut rester citee dans l'analyse meme si sa semantique n'est pas
prise en charge pour une decision automatique.

| Type de clause | Regle executable |
| --- | --- |
| `collision_coverage` | `collision_within_policy_period` |
| `mechanical_exclusion` | `mechanical_without_collision_exclusion` |
| `evidence_requirement` | `incident_and_damage_evidence_required` |
| `fraud_review` | `material_contradictions_require_review` |
| `deductible` | `deductible_from_eligible_repair` |

## Demonstration locale VeriClaim

Voir [les extensions et leur protocole](EXTENSIONS.md) pour les lettres PDF, les modèles locaux facultatifs, les traces et l'API.

Depuis ce depot, lancez le tableau de bord avec les dependances Python du
prototype. Les cinq dossiers officiels sont executes au premier demarrage.

```powershell
$veriState = Join-Path ([System.IO.Path]::GetTempPath()) ("vericlaim-jury-" + [guid]::NewGuid().ToString("N"))
python -m vericlaim.demo --port 0 --state $veriState --compute-eur-hour 0.10
```

Ouvrez l'adresse locale affichee dans le terminal. Le portail accepte les dossiers de test
autorises uniquement. Les preuves, les decisions et les erreurs proviennent
du meme flux que le CLI. La soumission locale utilise une edition synthetique
verifiee. Le stockage SQLite et les pieces restent dans `.vericlaim-demo/`,
ou le repertoire donne par `--state`. La commande reserve un nouveau dossier
et conserve les dossiers et revues anterieurs. Une revue ajoute un resultat justifie
a l'historique et conserve la proposition automatique. Le rapport JSON
telechargeable contient les deux, les preuves structurees, les references
de source, les clauses et les contributions du score. Les PDF peuvent etre inspectes via leurs
champs extraits et le fichier original. L'aperçu integre depend du navigateur.

Dans un dossier, ouvrez **Overview** pour lire la recommandation, le motif et
l'action suivante. Les liens ouvrent le formulaire, le devis, la clause ou la
photo a l'origine du constat. Une miniature ouvre la photo originale et les
suggestions du modele sont activables lorsque le dossier contient un resultat
compatible. **Print summary** imprime la synthese et **Download decision report**
conserve le rapport complet. Une absence de preuve suffisante conserve la
revue humaine et ne produit aucun montant de paiement.

Le serveur ecoute exclusivement sur `127.0.0.1`. Les mutations demandent une
origine identique et un jeton de session. Les fichiers sont bornes et leur
empreinte est reverifiee avant chaque lecture de source. Cet outil de
demonstration suppose un poste local de confiance et un seul operateur. Il
ne fournit pas l'authentification requise pour un service d'envoi public.

L'evaluation affiche les mesures du fichier `vericlaim/web/evaluation.json`.
`--evaluation` accepte aussi une sortie JSON du banc de tests existant.
`--compute-eur-hour` permet d'estimer un cout de calcul a partir du temps
observe. Le tableau affiche les plafonds des processus et la taille reelle
du journal local. La validation du modele sur CPU inclut les mesures de
latence et de memoire dans [les resultats](results/README.md). Le mode
`--specialist-workers 1` plafonne le traitement a un specialiste a la fois.
Le mode par defaut autorise deux specialistes par dossier, avec fusion
des preuves dans l'ordre forme, document, image. Les dossiers restent en serie.

### Modele de segmentation YOLO

L'option `vision` installe Ultralytics et ONNX Runtime. VeriClaim a execute
sur CPU le YOLO11m-seg final, entraine depuis une initialisation aleatoire
pendant 60 epoques a 768 px. Le convertisseur verifie l'empreinte du checkpoint
source et construit un bundle local avec l'export ONNX valide par le test de
parite Kaggle. Gardez le bundle hors du depot et des repertoires d'envoi.
Le prototype fonctionne aussi sans bundle vision.

```powershell
python -m pip install -e ".[vision]" -c training/vision-constraints.txt
python -m vericlaim.demo --model-manifest "C:/models/vehide/manifest.json" --model-sha256 "<SHA-256 approuve>" --device cpu
```

Le manifeste JSON declare `task: segment`, `model_id`, `revision` et
`artifacts`. Chaque entree d'artefact porte `file` et `sha256` et reste dans
le meme repertoire. `checkpoint` pointe vers le graphe `.onnx`. `classes`
contient une liste ordonnee de `{source, label}`. `source` correspond a la
classe du checkpoint et `label` est le nom canonique normalise. Le fichier
`preprocessing` contient `{"input":"exif_rgb","resize":"ultralytics_letterbox"}`.
`inference` fournit `image_size`, `confidence`, `iou`, `max_detections` et
`masks`. Pour un export Kaggle, `confidence` est le seuil de collecte et
`class_thresholds` conserve les seuils par classe appliques apres NMS.
Le fichier `evaluation` facultatif contient `split`, `images` et
`metrics` mesures. Le processus verifie les artefacts et charge une copie
privee du graphe verifie. `--device 0` demande un GPU CUDA. Cette option
requiert une version CUDA de PyTorch et le fournisseur CUDA d'ONNX Runtime.
La validation de cette version a ete realisee sur CPU.

Pour valider le vrai modele, executez le CLI sur un dossier de test avec
un PNG ou JPEG autorise, puis examinez `execution.stages[].inferences`.

```powershell
python -m vericlaim "C:/test-dossier/claim.json" --evidence-only --model-manifest "C:/models/vehide/manifest.json" --model-sha256 "<SHA-256 approuve>" --device cpu
```

Les boites et contours utilisent les pixels de l'image RGB orientee et
redimensionnee par le specialiste. Les contours sont limites a 64 points
par detection. Le rapport distingue une inference vide, un modele
indisponible, une sortie invalide et un echec d'inference. Les detections
appuient les autres preuves. Une inference vide signifie qu'aucune detection
n'a passe les seuils configures. Les SVG officiels restent des illustrations.

Le [guide final](FINAL_VERIFICATION.md) donne les commandes de conversion et
de verification du modele final, le parcours de demonstration et la liste de
rendu. La demonstration hors ligne utilise le depot clone et un repertoire
de roues Python. Les [resultats](results/README.md) presentent separement la decision
sur dossiers synthetiques et la detection sur VehiDE. Le seuil operationnel
est de 0,20. Le critere precision/rappel de developpement a echoue et le
criblage a signale 86 images potentiellement quasi dupliquees sur le holdout.

### Limites des decisions automatiques

Une exclusion mecanique exige une panne etablie et une negation explicite de
la collision. Une observation qualifiee ou un constat manquant laisse le cas
en revue. Une estimation de paiement exige un lien entre le sinistre et les
pieces reparees. Un devis mixte exige des lignes chiffrees dont le total et le
perimetre se reconcilient. CLM-SYN-001 part en revue sans paiement estime. Son
illustration et son devis global ne suffisent pas a associer la portiere et
l'aile au choc declare. Le resultat attendu du jeu officiel reste disponible
dans son fichier d'origine.
La [fiche de provenance d'entrainement](training/README.md) decrit les
empreintes des sources examinees et les informations a conserver pour la
reproduction du modele final.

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
