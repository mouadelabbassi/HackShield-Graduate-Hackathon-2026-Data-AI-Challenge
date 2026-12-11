# Extensions de VeriClaim

Le prototype traite les sinistres automobiles en EUR. Les deux formats officiels, le schéma EvidenceStore et les labels de référence restent inchangés. La police fictive des nouveaux états a une franchise de 150 EUR. Une base locale utilisant l'édition antérieure conserve sa franchise de 300 EUR et son historique.

## Exécution locale

Depuis la racine extraite du ZIP, créez un environnement Python 3.12 et installez les extras souhaités.

```powershell
py -3.12 -m venv .venv
$python = ".venv/Scripts/python.exe"
& $python -m pip install -e ".[letters,audio,semantic,api,test]"
$state = Join-Path $env:TEMP ("vericlaim-jury-" + [guid]::NewGuid().ToString("N"))
& $python -B -m vericlaim.demo --port 0 --state $state
```

Un lancement normal utilise `models.json` dans `%LOCALAPPDATA%/VeriClaim` (ou `~/.config/VeriClaim` sans `LOCALAPPDATA`) s'il existe. Ce fichier local associe `model_manifest` et `model_sha256`, ainsi que `audio_model` et `audio_sha256`. Les chemins relatifs partent du dossier de configuration. Utilisez l'interpréteur équipé des extras `vision`, `audio` et `letters`. L'option `--core` ignore cette configuration pour une démonstration sans modèles persistants.

Les lettres sont des projets. Le dossier permet de télécharger les deux versions PDF et le rapport JSON. Un projet de demande de pièces est disponible après avoir enregistré une demande dans le portail de revue. Les clauses et les déclarations citées restent dans leur langue source.

- **Audio.** Fournissez un dossier faster-whisper approuvé et complet avec `--audio-model`. Le modèle doit rester hors de l'espace de dépôt. Sur **Submit a claim**, le contrôle **Choose recording** et le statut de transcription figurent dans **Audio statement**. Après traitement, ouvrez **Overview → Audio statements** pour écouter l'original et consulter les segments horodatés. Le portail accepte les WAV PCM 16 bits mono ou stéréo, 8 à 48 kHz, 60 secondes maximum et 4 Mio par fichier. Le champ de confiance est un indicateur binaire du filtre de qualité, sans calibration. La langue et la voix ne contribuent pas au score de fraude. L'arbitre reçoit des constats structurés et leurs références. Il n'accède à aucune transcription brute.
- **Domaine.** Pour utiliser le classifieur NLI CPU, ajoutez `--domain-model` avec le dossier local contenant les trois fichiers approuvés. Le modèle peut s'abstenir. Un classement hors automobile corroboré par la baseline conduit à une revue. Un domaine déclaré hors périmètre s'arrête à la validation.
- **Arbitre.** `--advisor-gguf` active une expérience avec le modèle GGUF approuvé et l'extra `advisor`. Un seul appel isolé compare une proposition JSON à l'arbitre. Les désaccords et les erreurs sont consultables. L'arbitre déterministe conserve l'autorité.
- **Observabilité.** Après un nouveau dépôt, développez **Technical details** pour consulter la trace locale, les durées, les étapes, les compteurs et le statut des citations. Le coût s'appuie sur le taux fourni par `--compute-eur-hour`. La mémoire et le nombre exact de preuves rejetées peuvent rester inconnus. L'export Langfuse est une commande séparée et explicite avec l'extra `observability` et les variables `LANGFUSE_BASE_URL`, `LANGFUSE_PUBLIC_KEY` et `LANGFUSE_SECRET_KEY`. L'audit reste sur le poste. Seuls des compteurs, des durées et un identifiant d'exécution aléatoire passent par le filtre d'export.
- **API.** `python -m vericlaim.api --state <nouveau-dossier>` lance l'API FastAPI facultative en boucle locale. Le schéma OpenAPI est à `/docs`. Les écritures exigent le jeton récupéré à `/session` et une origine locale. Utilisez un état dédié pour cette instance.

Conservez les poids et les fichiers audio en dehors du dépôt. Les trois adaptateurs optionnels ne téléchargent aucun fichier à l'inférence.

## Évaluation

```powershell
python -m evaluation.evaluate_decisions --runs 3
python -m evaluation.extended_benchmark --output results/extended-holdout.json --compute-eur-hour 0.10 --sample-memory
python -m evaluation.extension_models speech <whisper-local> --audio-assets <wav-dossier> --output results/whisper-synthetic.json
python -m evaluation.extension_models domain <nli-local> --output results/zero-shot.json
python -m evaluation.extension_models advisor <modele.gguf> --output results/advisor.json
python -m evaluation.extension_dashboard
python -m evaluation.technical_report <rapport-technique.pdf>
```

La mesure mémoire demande `psutil`. Elle additionne la mémoire résidente échantillonnée du processus et de ses enfants, y compris les pages partagées. Le coût est une estimation locale basée sur le taux fourni par l'opérateur.

Le jeu de 200 est figé dans `evaluation/extended_holdout.json` avec son empreinte. Les labels ont été définis par scénarios avant exécution. Les combinaisons partagent dix familles de carrosserie et une structure de police synthétique. Les scores estiment la couverture de ces scénarios. Le jeu figé inclut des images corrompues mais les contradictions avec audio réel et le résultat ONNX vide sont vérifiés dans des parcours séparés. L'évaluation en conditions réelles, le support sémantique indépendant et les labels de fraude confirmée restent à établir.

Les données de fraude disponibles dans ce workspace se composent de cas synthétiques et de labels de risque, sans adjudication confirmée et sans séparation indépendante. Les labels tabulaires externes évoqués dans `DATASETS.md` n'ont pas été reliés aux caractéristiques vérifiées de l'EvidenceStore. Aucun modèle de gradient boosting n'est entraîné sur ces signaux. Le score à règles demeure la seule évaluation de risque utilisée à l'exploitation.

### Révisions des modèles facultatifs

Récupérez les fichiers depuis leurs sources si leur licence et l'autorisation de l'opérateur le permettent. Conservez-les hors du dépôt et vérifiez les empreintes avant de lancer le prototype. Les versions ci-dessous sont les références des expériences et ne sont pas distribuées dans le ZIP.

| Source et révision | Fichiers et SHA-256 |
| --- | --- |
| [`Systran/faster-whisper-base`](https://huggingface.co/Systran/faster-whisper-base/tree/ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66), `ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66` | `model.bin` `d01c3014881c9c6f3133c182f3d2887eb6ca1c789a7538c5c007196857a0a6a9` · `config.json` `56a6d8110d311f19c8f0471e562832c7527f146b567275bfca59fcf7c184da9a` · `tokenizer.json` `fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab` · `vocabulary.txt` `34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913` |
| [`onnx-community/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7-ONNX`](https://huggingface.co/onnx-community/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7-ONNX/tree/cdc8277b4682665e2f2e87cd83da7da07b153d75), `cdc8277b4682665e2f2e87cd83da7da07b153d75` | `onnx/model_quantized.onnx` `f1920d10296efd121a601b2161e8de9fa0c934a6c0331cd1764fd09a06a83041` · `config.json` `14877ff8e4699989ef08bed8fa570a803e1caef0cc0a35cb4372856deabba958` · `tokenizer.json` `ac9bd80d04d21b4df95917bdf7c750cbea28acc30a4462c76ca2b9c86d371863` |
| [`bartowski/Qwen2.5-0.5B-Instruct-GGUF`](https://huggingface.co/bartowski/Qwen2.5-0.5B-Instruct-GGUF/tree/41ba88dbac95fed2528c92514c131d73eb5a174b), `41ba88dbac95fed2528c92514c131d73eb5a174b` | `Qwen2.5-0.5B-Instruct-Q4_K_M.gguf` `6eb923e7d26e9cea28811e1a8e852009b21242fb157b26149d3b188f3a8c8653` |

Pour reproduire le test audio de bout en bout, créez les WAV à partir des six chaînes `SPEECH` de `evaluation/extension_models.py`, avec Microsoft Zira pour l'anglais et Microsoft Hortense pour le français. La génération Windows utilise `System.Speech.Synthesis.SpeechSynthesizer`, `SelectVoice`, `SetOutputToWaveFile` et `Speak`. Le nom WAV correspond à l'identifiant de la ligne. Un autre synthétiseur crée un autre jeu audio et peut changer le WER. Pour le test de contradiction, déposez `en-denial.wav` avec un formulaire affirmant un impact sur la portière avant gauche et un devis de la même portière. Vérifiez le motif `audio_event_conflict`, le repère temporel et les deux liens PDF.
