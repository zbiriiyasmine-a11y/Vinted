# Agent Vinted : achat-revente

Cet agent surveille Vinted pour les niches que tu choisis. Pour chaque annonce, il calcule ta marge réelle et te dit quoi faire : **acheter**, **négocier** (avec le prix à proposer et le message prêt à copier), **vérifier** (annonce suspecte) ou **ignorer**.

Il n'achète rien et n'envoie aucun message à ta place : il prépare la décision, c'est toi qui cliques.

## Ce qu'il optimise

| Étape de l'achat | Ce que fait l'agent |
|---|---|
| Trouver les annonces | Recherches enregistrées, les annonces les plus récentes d'abord. Une annonce publiée depuis peu a moins d'acheteurs en concurrence. |
| Connaître le prix du marché | Il relève les annonces comparables **sans** ton filtre de prix maximum, sinon la médiane serait faussée vers le bas. Il retire les prix aberrants et garde un historique de 30 jours. |
| Calculer la vraie marge | Il ajoute au prix les frais de Protection acheteurs, la livraison, l'emballage et tes frais de revente, puis calcule le bénéfice et la rentabilité. |
| Savoir jusqu'où monter | Il calcule le **prix d'achat maximum**, c'est-à-dire le prix le plus haut qui respecte à la fois ton bénéfice minimum et ta rentabilité minimum. |
| Négocier | Il propose une offre au prix maximum rentable, avec un message prêt à copier. |
| Acheter en lot | Il repère les vendeurs qui ont plusieurs bonnes affaires : une seule livraison à payer et une remise de lot à demander. |
| Éviter les pièges | Il signale les défauts mentionnés (« tache », « trou »…), les contrefaçons possibles (« type », « réplique »…) et les vendeurs mal notés ou sans avis. |
| Vérifier les photos (option) | Claude examine les photos des meilleurs candidats : risque de contrefaçon, état réel, défauts, attrait à la revente, questions à poser au vendeur. |
| Réagir vite | En mode surveillance, une alerte arrive sur ton téléphone (ntfy) dès qu'une nouvelle affaire apparaît. |

## Démarrage rapide (sans connaissances techniques)

### 1. Installer Python (une seule fois)

Télécharge Python 3.11 ou plus récent sur https://www.python.org/downloads/ et installe-le.
**Sur Windows**, coche bien la case **« Add python.exe to PATH »** au début de l'installation.

### 2. Télécharger l'agent

Sur la page GitHub du dépôt, clique sur le bouton vert **Code**, puis **Download ZIP**. Décompresse le fichier dans un dossier de ton choix, par exemple `Documents/Vinted`.

### 3. Lancer l'agent

- **Windows** : double-clique sur `lancer-windows.bat`.
- **Mac** : fais un clic droit sur `lancer-mac.command`, puis **Ouvrir**. La première fois seulement, macOS demande une confirmation.

Au premier lancement, l'installation prend environ une minute. Un menu apparaît ensuite :

```
1) Vérifier la connexion à Vinted (à faire en premier)
2) Lancer l'étude de marché (laisser tourner 3 à 7 jours)
3) Voir le rapport de l'étude de marché
4) Chercher les bonnes affaires maintenant
5) Surveiller les bonnes affaires en continu
6) Modifier la configuration
```

### 4. Vérifier la connexion (choix 1)

Le diagnostic contrôle que l'agent accède bien à Vinted et lit correctement les annonces : prix, marque, état, vendeur… Il enregistre un petit échantillon des données dans `diagnostic-vinted.json`.

- **« Tout est prêt »** : passe à l'étape suivante.
- **Un problème est signalé** : envoie le résultat affiché et le fichier `diagnostic-vinted.json` pour que l'agent soit adapté. Vinted modifie parfois le format de ses données.

### 5. Lancer l'étude de marché (choix 2)

L'agent relève les annonces de 20 niches toutes les 2 heures. Laisse la fenêtre ouverte **3 à 7 jours**, ordinateur allumé et connecté. Pour que l'ordinateur ne se mette pas en veille :

- **Windows** : Paramètres → Système → Alimentation → Mise en veille : « Jamais » ;
- **Mac** : le lanceur empêche lui-même la mise en veille tant que la fenêtre est ouverte. Laisse simplement le Mac branché et l'écran ouvert : capot fermé, un MacBook se met en veille quand même.

Tu peux consulter le rapport à tout moment avec le choix 3, depuis une deuxième fenêtre du lanceur. Les chiffres deviennent fiables après une journée environ, et solides après 3 jours. Si tu arrêtes l'étude et la relances plus tard, elle reprend avec les données déjà collectées.

### 6. Choisir tes niches, puis acheter

Une fois les niches choisies, indique-les dans la configuration (choix 6, sections `[[searches]]`). Utilise ensuite le choix 4 ou 5 pour trouver les annonces rentables dans ces niches.

## Utilisation en ligne de commande

```bash
python3 -m venv .venv && source .venv/bin/activate   # Windows : .venv\Scripts\activate
pip install -r requirements.txt
cp config.example.toml config.toml

python -m vinted_agent diagnostic        # vérifie la connexion et la lecture des annonces
python -m vinted_agent etude --watch     # étude de marché en continu
python -m vinted_agent etude --rapport   # régénère le rapport de l'étude
python -m vinted_agent scan              # bonnes affaires : un scan et un rapport
python -m vinted_agent watch -i 20       # bonnes affaires : scan toutes les 20 minutes avec alertes
python -m vinted_agent demo              # démonstration hors ligne
```

Chaque scan de bonnes affaires produit deux fichiers dans `rapports/` :

- `dernier-rapport.html` : des fiches triées par score, avec des filtres et un bouton pour copier les messages ;
- un fichier CSV (séparateur `;`) qui s'ouvre dans Excel ou Numbers.

## Étude de marché : quelles niches choisir

Vinted ne publie pas ses chiffres de ventes. L'agent les mesure lui-même en observant le site à intervalles réguliers :

1. À chaque passage, il relève les annonces les plus récentes de chaque niche.
2. Une annonce qu'il avait vue et qui a disparu au passage suivant est comptée comme **vendue**. Quelques-unes sont en réalité retirées par le vendeur. L'agent s'appuie sur les numéros d'annonce, qui augmentent avec le temps, pour savoir quelle période chaque passage couvre. Il ne dépend donc pas de l'heure de publication, que Vinted ne fournit pas toujours.
3. Au bout de quelques jours, il calcule pour chaque niche :
   - les **ventes par jour** ;
   - le **délai de vente** ;
   - le **taux de vente** (part des annonces qui partent) ;
   - le **prix réel des articles vendus** ;
   - la **marge possible** entre un achat bas et la revente.
4. Il attribue un score à chaque niche et une recommandation : **se concentrer**, **à tester** ou **éviter**.

Le rapport `rapports/etude-marche.html` est mis à jour à chaque passage. Sans section `[[niches]]` dans la configuration, l'étude part de 20 niches courantes de la revente (jeans Levi's, Ralph Lauren, Carhartt, The North Face, Patagonia, Nike, New Balance, Adidas Samba, Sézane, LEGO…). Ce ne sont que des hypothèses de départ, que l'étude confirme ou non.

Ne laisse tourner qu'un seul processus à la fois (étude ou surveillance). 20 niches × 2 pages représentent environ 40 requêtes par passage, toutes les 2 heures : c'est raisonnable. Évite d'augmenter beaucoup ces chiffres.

## Configuration (`config.toml`)

- **`[[searches]]`** : une section par niche. On y règle `search_text`, `price_to` et, en option, `brand_ids`, `size_ids`, `status_ids` et `catalog_ids`. Ces identifiants apparaissent dans l'URL quand tu filtres une recherche sur le site Vinted.
- **`resale_price`** (dans une recherche) : si tu connais ton prix de revente réel, indique-le. Il remplace l'estimation et rend les décisions beaucoup plus fiables.
- **`[targets]`** : `min_profit` (bénéfice minimum en euros) et `min_roi` (rentabilité minimum). Tu peux les redéfinir pour une recherche précise : par exemple 25 € minimum sur les doudounes, 8 € sur les jeans.
- **`[costs]`** : frais de Protection acheteurs, livraison, emballage. Vérifie le barème actuel de Vinted.
- **`resale_price_factor`** : les prix affichés sont plus hauts que les prix réels de vente. Par défaut, l'agent retient 85 % de la médiane. Ajuste ce chiffre avec tes propres ventes.

### Analyse des photos par Claude (facultatif)

1. Crée une clé API sur la console Anthropic et définis la variable `ANTHROPIC_API_KEY`.
2. Mets `enabled = true` dans la section `[ai]`.

Seuls les `max_items_per_scan` meilleurs candidats sont analysés, pour maîtriser le coût. Si Claude juge la contrefaçon probable, l'annonce passe en « À VÉRIFIER ».

### Alertes sur le téléphone

1. Installe l'application **ntfy** (gratuite, iOS ou Android).
2. Abonne-toi à un nom de sujet difficile à deviner.
3. Indique `notify_url = "https://ntfy.sh/ton-sujet"` dans la configuration.

Tu reçois une alerte pour chaque nouvelle annonce dont le score dépasse `notify_min_score`.

## Comment la décision est prise

```
coût total     = prix + 0,70 € + 5 % du prix + livraison + emballage + frais de revente
revente        = médiane des comparables × 0,85 × coefficient d'état   (ou ton resale_price)
prix maximum   = prix le plus haut tel que  bénéfice ≥ min_profit  ET  bénéfice / coût ≥ min_roi
```

- **ACHETER** : le prix affiché est inférieur ou égal au prix maximum.
- **NÉGOCIER** : le prix maximum vaut au moins 70 % du prix affiché. L'agent propose une offre à ce prix maximum.
- **À VÉRIFIER** : l'annonce est rentable mais suspecte (défaut, contrefaçon possible), ou il n'y a pas assez d'annonces comparables.
- **IGNORER** : la marge reste insuffisante, même après négociation.

Le **score** (de 0 à 100) sert à classer les annonces. Il tient compte de la rentabilité, du bénéfice en euros, de l'ancienneté de l'annonce, du nombre de favoris, de la fiabilité du vendeur, des alertes et de l'avis de Claude.

## Limites à connaître

- Vinted n'a pas d'API publique. L'agent utilise les mêmes requêtes que le site, en les espaçant. Ses conditions d'utilisation encadrent l'accès automatisé : garde un usage personnel avec un faible volume. Le site peut changer ou bloquer l'accès à tout moment.
- Les prix de vente réels ne sont pas publics. L'estimation repose sur les annonces en ligne, d'où l'intérêt de renseigner `resale_price` avec ton expérience.
- La description complète d'une annonce n'apparaît pas dans les résultats de recherche. Les alertes se basent donc surtout sur le titre (et sur les photos si l'IA est activée).

## Tests

```bash
python -m pytest
```
