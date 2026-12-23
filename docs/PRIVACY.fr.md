[English](PRIVACY.md) · **Français**

# Vie privée

**Lutin n'envoie rien sur toi, nulle part.** Pas de compte, pas de télémétrie, pas de statistiques. Tes conversations, ta mémoire et tes fichiers restent sur ta machine ; le programme qui reçoit tes messages est le moteur de ta machine (ou de ton conteneur), sauf si **tu** choisis un moteur ailleurs et que tu l'autorises pour un projet.

Les contacts réseau que Lutin peut faire, et quand :

| Contact | Quand | Ce qui est envoyé | Pour le couper |
|---|---|---|---|
| Un moteur sur une autre machine de ton réseau, ou chez un fournisseur en ligne, que **tu** as réglé | seulement pour les projets où tu as autorisé « Réseau local » ou « Internet » (les deux sont fermés) | ta demande et ce que Lutin lit pour y répondre (fichiers, mémoire, pages), les secrets reconnus étant masqués avant | laisse les deux interrupteurs fermés, ou mode hors ligne strict |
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

**Les recherches web sont nettoyées avant de partir.** Pour chaque service de recherche extérieur (Brave, Tavily, Exa, Perplexity, DuckDuckGo, Bing), Lutin retire d'abord de la requête ce qui ne doit jamais partir : adresses e-mail, numéros de téléphone, numéros de carte bancaire (vérifiés par la clé de Luhn), IBAN, clés et jetons, adresses du réseau local, chemins qui contiennent un nom d'utilisateur. Il te dit quelles catégories ont été retirées (jamais les valeurs), sans appeler de modèle, donc sans délai. Un SearXNG chez toi reçoit la requête telle quelle. Les 300 dernières recherches sont gardées (`sorties.jsonl`).

**Un modèle en ligne, c'est ton choix, pour une conversation.** Sans une clé à toi, Lutin ne joint aucun fournisseur. Avec une clé, le projet garde quand même ses textes ici : la première demande s'arrête, te montre mot pour mot ce qui partirait et ce qu'elle peut coûter au plus, et attend. Tu l'envoies une fois, tu autorises le projet, ou tu réponds sur ta machine. Les adresses e-mail, numéros de téléphone, IBAN, numéros de carte et le nom de compte dans les chemins partent sous un faux nom, remis à la bonne valeur dans la réponse. **Les noms de personnes ne sont pas reconnus** : relis le texte quand c'est important. Rien ne part au-delà du budget du mois. Ce qu'un fournisseur fait d'une demande reçue dépend de ses propres conditions.

**Le Journal montre ce qui est parti.** Chaque demande à un modèle ailleurs, recherche web, page lue, appel de connecteur, notification et requête d'extension a sa ligne : quand, vers qui, jusqu'où (machine associée, réseau local, Internet), pourquoi, et ce qui a été retiré avant. Pour une demande à un modèle, le texte exact est à un clic, gardé 90 jours. Si la ligne ne peut pas être écrite, la demande ne part pas. Une réponse qui ne vient pas de ta machine le dit dans la conversation. Le journal reste sur ta machine ; tu peux l'exporter, supprimer les textes ou le vider. À côté, « Autorisations » tient ce que chaque projet laisse sortir.

Le **mode hors ligne strict** (`lutin offline on`, la case « Hors ligne », ou `LUTIN_HORS_LIGNE=1`) bloque tous ces contacts ; seules cette machine et Ollama sont jointes. Un test surveille les connexions réelles.

Ce qui reste sur ton disque : configuration, conversations, mémoire, journal des actions (jamais le contenu des fichiers ni la sortie des commandes), sauvegardes des fichiers modifiés. Voir [SECURITY.fr.md](SECURITY.fr.md) pour savoir qui peut atteindre la page.

Composants tiers : Ollama et les modèles ont leurs propres conditions de vie privée et de licence ; Lutin n'embarque aucun modèle.
