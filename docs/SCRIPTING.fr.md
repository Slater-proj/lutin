# Utiliser Lutin depuis un script

*[English](SCRIPTING.md)*

Quatre portes permettent à un programme d'utiliser Lutin sans sa page. Prends la plus petite qui suffit :

| Porte | Ce qu'elle donne | Qui peut s'en servir |
|---|---|---|
| [Le point d'accès OpenAI `/v1`](#1-le-point-daccès-openai-v1) | les modèles de cette machine, texte et images ; ni outil, ni fichier, ni mémoire | un programme qui a un jeton que tu as créé pour lui |
| [L'API `/api/v1`](#2-lapi-apiv1) | tout ce que fait la page (conversations, projets, travaux de fond, lots…) | un programme de cette machine qui lit le fichier de console |
| [La ligne de commande](#3-la-ligne-de-commande) | `lutin run`, `lutin batch` et les autres commandes | toi, dans un terminal de cette machine |
| [Le mode lot](#4-le-mode-lot) | une consigne appliquée à beaucoup de fichiers, un fichier de réponse chacun | par l'API ou la ligne de commande |

Chaque exemple ci-dessous est lancé par les tests de Lutin (`tests/test_scripting_page.py`), dans cette page et dans sa
version anglaise, contre un Lutin doté d'un modèle de remplacement. Les exemples shell sont écrits pour un shell POSIX
(bash, zsh, Git Bash) ; dans PowerShell, écris `$env:LUTIN_TOKEN` au lieu de `$LUTIN_TOKEN`. Les exemples Python
n'utilisent que la bibliothèque standard.

Les exemples lisent quelques variables d'environnement, pour que tu puisses les copier tels quels :

| Variable | Ce qu'il faut y mettre |
|---|---|
| `LUTIN_URL` | l'adresse de Lutin, `http://127.0.0.1:8777` par défaut (Machines › API l'affiche) |
| `LUTIN_TOKEN` | un jeton du point d'accès OpenAI (Machines › API › Jetons) |
| `LUTIN_CONSOLE` | le fichier de console du dossier de données de Lutin : `%APPDATA%\Lutin\donnees\console.json` sous Windows, `~/.local/share/lutin/console.json` sous Linux, `$LUTIN_HOME/donnees/console.json` en mode portable |

## 1. Le point d'accès OpenAI `/v1`

Une simple porte vers les modèles : éditeurs, carnets et bibliothèques clientes d'OpenAI peuvent s'y brancher. Il est
**désactivé par défaut**. Active-le dans Machines › API (ou `PATCH /api/v1/openai-endpoint {"enabled": true,
"understood": true}`), puis crée un jeton au même endroit : il n'est montré qu'une fois, il expire (30 jours par
défaut) et se révoque aussitôt. Un jeton donne les modèles de cette machine et rien d'autre : ni outil, ni fichier, ni
mémoire, ni conversation, jamais le reste de l'API. Détails : [ADR 0035](adr/0035-an-openai-compatible-endpoint-off-by-default.md)
et [ADR 0042](adr/0042-images-in-the-openai-endpoint.md).

Les modèles installés :

```sh
curl -s "$LUTIN_URL/v1/models" -H "Authorization: Bearer $LUTIN_TOKEN"
```

Une question :

```sh
curl -s "$LUTIN_URL/v1/chat/completions" -H "Authorization: Bearer $LUTIN_TOKEN" -H "Content-Type: application/json" -d '{"model": "qwen3:4b", "messages": [{"role": "user", "content": "Say hello in French."}]}'
```

La même en Python, avec la réponse affichée au fil de l'écriture (`"stream": true` envoie des événements serveur) :

```python
import json
import os
import urllib.request

request = urllib.request.Request(
    os.environ["LUTIN_URL"] + "/v1/chat/completions",
    data=json.dumps({
        "model": "qwen3:4b",
        "messages": [{"role": "user", "content": "Say hello in French."}],
        "stream": True,
    }).encode("utf-8"),
    headers={"Authorization": "Bearer " + os.environ["LUTIN_TOKEN"], "Content-Type": "application/json"},
)
with urllib.request.urlopen(request) as answer:
    for line in answer:
        line = line.decode("utf-8").strip()
        if line.startswith("data: ") and line != "data: [DONE]":
            chunk = json.loads(line[6:])
            if chunk["choices"]:
                print(chunk["choices"][0]["delta"].get("content", ""), end="", flush=True)
print()
```

Une image va dans un message `user`, sous forme d'adresse `data:` (PNG, JPEG, GIF ou WebP ; 8 images et 20 Mo par
requête au plus). Un modèle qui ne voit pas les images est refusé, avec la liste des modèles installés qui les voient
(`model_not_vision`) : il n'est jamais remplacé dans ton dos.

```python
import base64
import json
import os
import urllib.request

with open("photo.png", "rb") as file:
    picture = "data:image/png;base64," + base64.b64encode(file.read()).decode("ascii")
body = {
    "model": "qwen3:4b",
    "messages": [{"role": "user", "content": [
        {"type": "text", "text": "What is in this picture?"},
        {"type": "image_url", "image_url": {"url": picture}},
    ]}],
}
request = urllib.request.Request(
    os.environ["LUTIN_URL"] + "/v1/chat/completions",
    data=json.dumps(body).encode("utf-8"),
    headers={"Authorization": "Bearer " + os.environ["LUTIN_TOKEN"], "Content-Type": "application/json"},
)
with urllib.request.urlopen(request) as answer:
    print(json.load(answer)["choices"][0]["message"]["content"])
```

Les erreurs ont la forme d'OpenAI (`{"error": {"message", "type", "param", "code"}}`) : les bibliothèques clientes les
affichent.

## 2. L'API `/api/v1`

L'API qu'utilise la page elle-même : conversations, projets, réglages, travaux de fond, lots. Ses routes sont listées,
avec le droit que chacune demande, dans [API_V1.md](modernization/API_V1.md). Un programme **de cette machine** l'appelle
avec le jeton de console : au démarrage, Lutin écrit son adresse et ce jeton dans `console.json`, dans son dossier de
données, lisible par ton seul utilisateur. Envoie le jeton dans l'en-tête `X-Token`. Un nouveau jeton est créé à chaque
démarrage de Lutin : relis le fichier à chaque fois.

```python
import json
import os
import urllib.request

with open(os.environ["LUTIN_CONSOLE"], encoding="utf-8") as file:
    console = json.load(file)


def api(method, path, body=None):
    request = urllib.request.Request(
        console["adresse"] + "/api/v1" + path,
        data=None if body is None else json.dumps(body).encode("utf-8"),
        headers={"X-Token": console["jeton"], "Content-Type": "application/json"},
        method=method,
    )
    with urllib.request.urlopen(request) as answer:
        return json.load(answer)


jobs = api("GET", "/background-jobs")["jobs"]
print(len(jobs), "background jobs")
for job in jobs:
    print(job["id"], job["kind"], job["state"], job["name"])
```

Le jeton de console est une clé de tout ce que Lutin fait pour toi : ne le copie jamais sur une autre machine. Un autre
appareil utilise la page après appairage (`lutin pin`), jamais ce jeton.

## 3. La ligne de commande

Les commandes du terminal sont listées dans l'[aide-mémoire](REFERENCE.fr.md#dans-le-terminal) ; `lutin --help` explique chacune. Deux sont
faites pour les scripts :

- `lutin run "tâche"` lance une tâche sans personne pour répondre : ce qui demande un accord est refusé et dit.
  `--json` affiche les événements (un objet JSON par ligne) puis une ligne `result` ; le code de sortie vaut 0 quand
  c'est fait, 1 en cas d'échec, 2 quand Lutin ne tourne pas, 3 quand quelque chose a été refusé. `--auto-writes` et
  `--auto-commands` les autorisent.
- `lutin batch` et `lutin batch-status`, ci-dessous.

## 4. Le mode lot

Une consigne appliquée à beaucoup de fichiers : décrire 300 photos, résumer un dossier de rapports, extraire des
champs de factures. Les entrées sont des fichiers de tes dossiers de travail (images comprises, pour un modèle qui
voit) ; le dossier de sortie, lui aussi dans un dossier de travail, reçoit un fichier de réponse par entrée et une
ligne de `results.jsonl` par fichier (`{"file", "status", "answer" | "error", "seconds"}`) ; une entrée n'est jamais
écrite. Un appel à la fois par défaut (jusqu'à 4), une limite par minute facultative, et un lot cède la place à une
conversation. Le lancer vaut accord : aucune question par fichier. Le lot tourne ensuite dans les travaux de fond du
Lutin qui tourne ([ADR 0043](adr/0043-a-batch-mode-for-scripts.md)). Un chemin relatif se lit depuis le dossier de
travail en cours de Lutin (l'API) ou depuis le dossier du terminal (la ligne de commande).

Depuis la ligne de commande (`--wait` le suit jusqu'au bout ; `--json` demande chaque réponse en JSON) :

```sh
lutin batch "Describe this document in one sentence." --folder notes --patterns "*.md" --output summaries
```

Par l'API, avec la fonction `api` de la section 2 :

```python
created = api("POST", "/batches", {
    "name": "Summaries",
    "instruction": "Describe this document in one sentence.",
    "folder": "notes",
    "patterns": "*.md",
    "output": "summaries-api",
})["job"]
print(created["id"], created["state"], created["files"])
print(api("GET", "/batches/" + created["id"])["job"]["output"])
```

`lutin batch-status <id>` et `GET /api/v1/batches/<id>` disent où en est un lot ; l'écran des travaux de fond le montre
aussi, avec pause, reprise et suppression.
