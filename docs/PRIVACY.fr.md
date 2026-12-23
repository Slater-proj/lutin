[English](PRIVACY.md) · **Français**

# Vie privée

**Lutin n'envoie rien sur toi, nulle part.** Pas de compte, pas de télémétrie, pas de statistiques. Tes conversations, ta mémoire et tes fichiers restent sur ta machine ; le seul programme qui reçoit tes messages est l'Ollama de ta machine (ou de ton conteneur).

Les contacts réseau que Lutin peut faire, et quand :

| Contact | Quand | Ce qui est envoyé | Pour le couper |
|---|---|---|---|
| `api.github.com` (dernière version de Lutin) | au démarrage, puis une fois par jour au plus | une requête anonyme (ton adresse IP et le nom du programme, comme pour toute requête web) | le réglage « vérifier les mises à jour » (`verifier_maj`), ou le mode hors ligne strict |
| `raw.githubusercontent.com` (catalogue de modèles) | au démarrage, une fois par jour au plus, et quand tu cliques sur « Chercher de nouveaux modèles » | une requête anonyme | pareil |
| `registry.ollama.ai` (empreintes des modèles) | avec la vérification des mises à jour de modèles | une requête anonyme qui nomme les modèles installés | pareil |
| `ollama.com` (téléchargement d'un modèle) | seulement quand **toi** tu installes un modèle (c'est Ollama qui le fait) | ce qu'envoie Ollama | le mode hors ligne strict le refuse |
| Ton SearXNG (si tu en as installé un ; il interroge d'autres moteurs pour toi), Brave Search (seulement si tu as donné une clé), DuckDuckGo, Bing, et les pages web demandées (voir [WEB_SEARCH.fr.md](WEB_SEARCH.fr.md)) | seulement si la case « Web » est cochée, quand le modèle cherche ou lit une page | les mots recherchés, ou l'adresse de la page | décocher « Web », ou le mode hors ligne strict |
| Telegram, ton serveur de courrier, X (seulement si **tu** actives l'addon correspondant) | tant que l'addon est actif | ce que l'addon envoie : les réponses rédigées pour les messages reçus ou les publications que tu valides, et les identifiants de connexion (rangés à part, jamais écrits dans le journal) | laisse l'addon désactivé (ils le sont tous par défaut), ou mode hors ligne strict |
| GitHub et PyPI | seulement pendant les scripts d'installation ou `lutin update` | une requête anonyme | ne pas les lancer |
| `api.github.com` et `raw.githubusercontent.com` (skills tiers) | seulement quand **tu** cherches, ouvres ou installes un skill dans la boutique | le dépôt et le dossier que tu regardes ; ton jeton GitHub, si tu en as donné un, va à `api.github.com` seulement | le mode hors ligne strict le refuse |
| `skills.sh` (annuaire de skills) | seulement quand **tu** cherches dans l'annuaire, dans la boutique (le choix est affiché avant la recherche) | les mots que tu as tapés, en requête anonyme ; jamais ton jeton GitHub, ni rien de tes fichiers ou de tes conversations | choisir « Mes sources » plutôt que l'annuaire, ou le mode hors ligne strict |
| Ton collecteur OpenTelemetry (OTLP/HTTP), seulement si **toi** tu actives l'export des traces et tapes son adresse | à la fin de chaque tour, ou quand tu demandes un export | les étendues du tour : identifiants, heures, issue, catégorie d'échec, noms d'étapes et d'outils, comptes ; le texte des messages seulement si tu actives aussi `otlp_content` et que le niveau de traces l'a gardé | désactivé par défaut ; refusé en mode hors ligne strict ; une adresse qui n'est pas cette machine est refusée sauf si tu autorises une adresse distante (réglages `otlp_export`, `otlp_endpoint`, `otlp_allow_remote`, `otlp_content`) |

**Les recherches web sont nettoyées avant de partir.** Pour chaque service de recherche extérieur (Brave, Tavily, Exa, Perplexity, DuckDuckGo, Bing), Lutin retire d'abord de la requête ce qui ne doit jamais partir : adresses e-mail, numéros de téléphone, numéros de carte bancaire (vérifiés par la clé de Luhn), IBAN, clés et jetons, adresses du réseau local, chemins qui contiennent un nom d'utilisateur. Il te dit quelles catégories ont été retirées (jamais les valeurs), sans appeler de modèle, donc sans délai. Un SearXNG chez toi reçoit la requête telle quelle. **Machines › État et santé › « Ce qui est sorti de cette machine »** liste les dernières recherches envoyées (heure, service, requête telle qu'elle est partie) et se vide ; le fichier (`sorties.jsonl`) garde 300 entrées au plus.

Le **mode hors ligne strict** (`lutin offline on`, la case « Hors ligne », ou `LUTIN_HORS_LIGNE=1`) bloque tous ces contacts ; seules cette machine et Ollama sont jointes. Un test surveille les connexions réelles.

Ce qui reste sur ton disque : configuration, conversations, mémoire, journal des actions (jamais le contenu des fichiers ni la sortie des commandes), sauvegardes des fichiers modifiés. Voir [SECURITY.fr.md](SECURITY.fr.md) pour savoir qui peut atteindre la page.

Composants tiers : Ollama et les modèles ont leurs propres conditions de vie privée et de licence ; Lutin n'embarque aucun modèle.
