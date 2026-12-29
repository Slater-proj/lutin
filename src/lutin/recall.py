"""Rappel : recherche par mots dans les documents et les anciennes conversations."""

from pathlib import Path
from .i18n import t as _t
import collections
import fnmatch
import hashlib
import json
import math
import os
import re
import threading
import unicodedata
from . import app_context as _context
from . import archive
from . import embeddings
from . import text_extraction
from . import modes
from . import project_index  # with the rest: threads that met it first at the same time broke its import
from . import provenance, recall_cache, recall_meaning
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy


# --------------------------------------------------------------------------- recall: word search in the documents and the old conversations
STOP_WORDS = {
    "les",
    "des",
    "une",
    "dans",
    "pour",
    "par",
    "sur",
    "avec",
    "sans",
    "est",
    "sont",
    "ete",
    "etre",
    "elle",
    "ils",
    "elles",
    "nous",
    "vous",
    "leur",
    "leurs",
    "cette",
    "ces",
    "cet",
    "que",
    "qui",
    "quoi",
    "dont",
    "mais",
    "donc",
    "car",
    "aux",
    "son",
    "sa",
    "ses",
    "mon",
    "ma",
    "mes",
    "ton",
    "ta",
    "tes",
    "the",
    "and",
    "for",
    "with",
    "that",
    "this",
    "from",
    "not",
    "are",
    "was",
    "has",
    "have",
}


# One index per work folder (F-3a): two turns in two folders each search their own documents.
RECALL = _context.PerRoot(
    lambda: {"signature": None, "morceaux": [], "df": collections.Counter(), "moyenne": 1.0, "erreurs": []}
)
# where to put PDFs, Word documents and notes: really read, with the page or slide in the quote
DOCUMENT_FOLDERS = (
    "docs",
    "documents",
)
MAX_DOCUMENTS = 300
PARTS_CACHE = {}
# file -> (signature, pieces, error, word frequencies): only the changed files are read again. Per work folder, so
# that a turn in one folder does not drop the other's files from the cache; one update at a time.
INDEX_CACHE = _context.PerRoot(dict)
INDEX_LOCK = threading.RLock()
# key of a file_chunks error: the file was only read in part (unreadable for a moment), so the index is not kept in cache
REREAD = "relire"
MAX_TEXT_SIZE = 600_000


def words(text):
    """The search words of a text: lower case, without accents, at least 3 characters, stop words left out, plurals reduced."""
    t = unicodedata.normalize("NFD", str(text).lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return [singular(m) for m in re.findall(r"[a-z0-9_]{3,}", t) if m not in STOP_WORDS]


def singular(word):
    """ "chats" -> "chat", "fonctions" -> "fonction", "tests" -> "test": the plural (French and English) must not stop a passage
    from being found. Words ending in -ss, -us, -is stay as they are ("access", "bonus", "mois")."""
    if len(word) > 4 and word.endswith(("s", "x")) and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def recall_sources():
    """The documents that can be searched: docs/, skills/, the assistant's memories, then the saved conversations."""
    if (_context.root() / "CLAUDE.md").is_file():
        yield _context.root() / "CLAUDE.md"
    text_globs = ("*.md", "*.txt")
    sources = [
        (_context.root() / d, text_globs + tuple("*" + e for e in text_extraction.FORMATS)) for d in DOCUMENT_FOLDERS
    ] + [
        (_context.root() / "skills", ("*.md",)),
        (_context.root() / ".claude", ("*.md",)),
        (_m.MEMORY, ("*.md",)),
    ]
    seen, documents = set(), 0
    for dossier, motifs in sources:
        if dossier.is_dir():
            for racine, sous, noms in os.walk(str(dossier)):
                sous[:] = sorted(s for s in sous if s not in _m.IGNORED_FOLDERS)
                for name in sorted(noms):
                    if any(fnmatch.fnmatch(name.lower(), p) for p in motifs):
                        f = Path(racine) / name
                        if f in seen:
                            continue
                        seen.add(f)
                        if f.suffix.lower() in text_extraction.FORMATS:
                            documents += 1
                            if documents > MAX_DOCUMENTS:
                                continue
                        yield f
    from . import store

    for ident in sorted(store.ids()):
        yield ConversationRef(ident)


def indexed_by_recall(rel):
    """True when `recall_sources` reads this file of the work folder itself (`rel`: its path in the folder, with forward
    slashes): CLAUDE.md, the documents of DOCUMENT_FOLDERS, and the Markdown files of skills/ and .claude/. The index of
    the project's files (`project_index`) leaves them to it, so that a passage does not come back twice."""
    parts = Path(rel).parts
    if not parts:
        return False
    if len(parts) == 1:
        return parts[0] == "CLAUDE.md"
    name = parts[-1].lower()
    if parts[0] in DOCUMENT_FOLDERS:
        return any(fnmatch.fnmatch(name, p) for p in ("*.md", "*.txt", *("*" + e for e in text_extraction.FORMATS)))
    return parts[0] in ("skills", ".claude") and name.endswith(".md")


class ConversationRef:
    """A conversation as a source of the recall index (lutin.store, ADR 0017): what the index asks of a file (a key, a signature that changes when
    the conversation does, its content), without a file."""

    def __init__(self, ident):
        self.stem = ident
        self.suffix = ".conversation"

    def __str__(self):
        return "conversation:" + self.stem

    def read(self):
        from . import store

        return store.read(self.stem)

    def signature(self):
        """Changes when the conversation is written: its date « maj » and its number of messages. OSError when it is gone, as for a file."""
        from . import store

        entry = store.summary(self.stem)
        if entry is None:
            raise FileNotFoundError(self.stem)
        return (entry["maj"], entry["messages"])

    def fingerprint(self):
        from . import store

        return store.fingerprint(self.stem)


def split_text(text, source, default_title="", roles=None):
    """Pieces of about 800 characters, cut at the Markdown headings and at the paragraphs. `roles`: who wrote each line
    (one per line of `text`, None for a line of no one); each piece then says its tier (`provenance`)."""
    pieces, current, title = [], [], default_title
    writers = set()

    def close_chunk():
        if current:
            body = "\n".join(current).strip()
            if len(body) > 40:
                pieces.append({"source": source, "titre": title, "texte": body})
                if roles is not None:
                    pieces[-1]["tier"] = provenance.of_roles(writers)
            current.clear()
        writers.clear()

    size = 0
    for number, line in enumerate(text.splitlines()):
        if line.startswith("#"):
            close_chunk()
            size = 0
            title = line.lstrip("# ").strip()[:80]
        current.append(line)
        if roles is not None and number < len(roles) and line.strip():
            writers.add(roles[number])
        size += len(line) + 1
        if size > 800 and not line.strip():
            close_chunk()
            size = 0
    close_chunk()
    return pieces


def document_parts(f):
    """[(part title, text)] of a document, read only once: in memory, then in donnees/cache-documents/ (key: path, date,
    size). ExtractionError when unreadable."""
    st = Path(f).stat()
    key = (str(f), st.st_mtime_ns, st.st_size)
    if key in PARTS_CACHE:
        return PARTS_CACHE[key]
    cache_file = (
        _m.DATA / "cache-documents" / (hashlib.sha1("|".join(map(str, key)).encode("utf-8")).hexdigest() + ".json")
    )
    try:
        parts = [tuple(p) for p in json.loads(cache_file.read_text(encoding="utf-8"))]
    except (OSError, ValueError, TypeError):
        parts = text_extraction.parts(f)
        try:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            _m.write_atomic(cache_file, json.dumps(parts, ensure_ascii=False))
        except OSError:
            pass
    PARTS_CACHE.clear() if len(PARTS_CACHE) > 400 else None
    PARTS_CACHE[key] = parts
    return parts


def recall_label(f):
    """Name shown for a document: its path in the working folder, or "memoire/..." for the memories (which live in the data
    folder, outside the project)."""
    try:
        return _m.rel(f)
    except ValueError:
        try:
            return "memoire/" + Path(f).resolve().relative_to(_m.MEMORY.resolve()).as_posix()
        except ValueError:
            return Path(f).name


def conversation_text(c):
    """(the text of a conversation as it is searched, who wrote each of its lines): its summary, its messages, then the
    beginning that the automatic summary removed. OSError when its archive is held by another program."""
    parts = []
    if c.get("resume"):
        parts += [("assistant", "# Résumé\n" + c["resume"])]
    said = [
        (m["role"], m["content"])
        for m in c.get("messages", [])
        if m.get("role") in ("user", "assistant") and m.get("content")
    ]
    archived = archive.messages_of(c.get("id"), strict=True)

    def marked(messages):
        return [(role, "[{}] {}".format("moi" if role == "user" else "assistant", text)) for role, text in messages]

    parts += marked(said)
    if archived:
        first, *others = marked(archived)
        parts += [(None, "# Début de la conversation (avant le résumé)"), first, *others]
    lines, roles = [], []
    for index, (role, text) in enumerate(parts):
        # the heading of the archive is followed by its first message at once, every other part by an empty line
        end = "\n" if role is None else "\n\n" if index + 1 < len(parts) else ""
        cut = (text + end).splitlines()
        lines += cut
        roles += [role] * len(cut)
    return "\n".join(lines), roles


def file_chunks(f):
    """The pieces of a file, with their word counts. Returns (pieces, error or None)."""
    pieces, error = [], None
    try:
        if f.suffix.lower() in text_extraction.FORMATS:
            try:
                for title, text in document_parts(f):
                    pieces += split_text(text, recall_label(f), title)
            except text_extraction.ExtractionError as e:
                error = {"nom": recall_label(f), "message": str(e)}
        elif isinstance(f, ConversationRef):
            c = f.read()
            if c:
                name = "conversation « {} »".format(c.get("titre", "")[:60])
                text, roles = conversation_text(c)
                for piece in split_text(text, name, roles=roles):
                    piece["conv"] = c.get("id")
                    piece["cite"] = "conv:" + str(c.get("id"))
                    piece["date"] = str(c.get("maj") or "")[:10]
                    pieces.append(piece)
        elif f.stat().st_size <= MAX_TEXT_SIZE:
            pieces += split_text(f.read_text(encoding="utf-8", errors="replace"), recall_label(f))
    except OSError as e:
        # read only in part (a file or an archive held for a moment): the error says so, and the indexes do not keep it in
        # cache under the file's signature (before, the incomplete index stayed until the file changed again)
        error = {"nom": str(f) if isinstance(f, ConversationRef) else recall_label(f), "message": str(e), REREAD: True}
    for m in pieces:
        m.setdefault("tier", provenance.FILE)
        m["tf"] = collections.Counter(words(m["titre"] + " " + m["texte"]))
        m["longueur"] = sum(m["tf"].values()) or 1
    return pieces, error


def file_signature(f):
    """What tells that a file changed: its date and size, and for a conversation, those of its archive."""
    if isinstance(f, ConversationRef):
        sig = f.signature()
    else:
        st = f.stat()
        sig = (st.st_mtime_ns, st.st_size)
    if isinstance(f, ConversationRef):
        try:
            archive_stat = archive.path_of(f.stem).stat()
            sig += (archive_stat.st_mtime_ns, archive_stat.st_size)
        except (OSError, ValueError):
            pass
    return sig


def index_recall():
    """Brings the index up to date: only the files that changed are read and cut again (a long conversation that grows does
    not force a full rebuild)."""
    with INDEX_LOCK:
        _index_recall()


def _index_recall():
    files = list(recall_sources())
    signature, present = [], {}
    for f in files:
        try:
            sig = file_signature(f)
        except OSError:
            continue
        signature.append((str(f), sig))
        present[str(f)] = (f, sig)
    signature = tuple(signature)
    if RECALL["signature"] == signature:
        return
    for key in [k for k in INDEX_CACHE if k not in present]:
        del INDEX_CACHE[key]
    changed = {key: sig for key, (_, sig) in present.items() if key not in INDEX_CACHE or INDEX_CACHE[key][0] != sig}
    # a kept row serves from one start to the next: for a conversation, its date is not enough
    stamps = {
        key: (sig, present[key][0].fingerprint()) if isinstance(present[key][0], ConversationRef) else sig
        for key, sig in changed.items()
    }
    kept, cut = recall_cache.load(stamps, _context.root()), {}
    for key, (f, sig) in present.items():
        if key in changed:
            pieces_f, error_f = (kept[key], None) if key in kept else file_chunks(f)
            if key not in kept and error_f is None:
                cut[key] = (stamps[key], pieces_f)
            df_f = collections.Counter()
            for m in pieces_f:
                df_f.update(m["tf"].keys())
            if (error_f or {}).get(REREAD):
                sig, signature = None, None  # relu au prochain appel
            INDEX_CACHE[key] = (sig, pieces_f, error_f, df_f)
    recall_cache.save(cut, _context.root(), present)
    pieces, errors, df = [], [], collections.Counter()
    for key in present:
        _, pieces_f, error_f, df_f = INDEX_CACHE[key]
        pieces += pieces_f
        df.update(df_f)
        if error_f:
            errors.append(error_f)
    RECALL.update(
        {
            "erreurs": errors,
            "signature": signature,
            "morceaux": pieces,
            "df": df,
            "moyenne": (sum(m["longueur"] for m in pieces) / len(pieces)) if pieces else 1.0,
        }
    )


def recall_passages(query, count=5, exclude_conv="", min_terms=1, only_conv="", project=""):
    """The most relevant passages: list of {score, m, trouves}, by words (BM25) and, when the search by meaning is on, by
    meaning. exclude_conv: conversation to skip (the current one); min_terms: minimal number of words of the query present
    in the passage (to keep only really linked passages: above one, the meaning only changes their order). only_conv:
    search only in this conversation (archived beginning included). project: the one that asks."""
    terms = set(words(query))
    if not terms:
        return []
    index_recall()
    every = RECALL["morceaux"]

    def wanted(m):
        return not (exclude_conv and m.get("conv") == exclude_conv) and not (only_conv and m.get("conv") != only_conv)

    recall_meaning.start(every)
    close = recall_meaning.ranked(every, query, max(count, POOL), wanted, project)
    pieces = [m for m in every if wanted(m)]
    by_words = rank_chunks(
        pieces, RECALL["df"], RECALL["moyenne"], len(every), terms, max(count, POOL) if close else count, min_terms
    )
    if not close:
        return by_words
    by_meaning = [(every[place], similarity) for place, similarity in close]
    if min_terms > 1:
        linked = {id(p["m"]) for p in by_words}
        by_meaning = [pair for pair in by_meaning if id(pair[0]) in linked]
    return fused(by_words, by_meaning, terms)[:count]


POOL = 20  # what each ranking brings to the merge


def fused(by_words, by_meaning, terms):
    """The passages found by words and [(piece, similarity)] found by meaning, merged by reciprocal ranks: a passage ranked
    well by one OR by the other comes up. One found by meaning alone has « trouves » 0 and its similarity as score."""
    ranks = {}
    for r, p in enumerate(by_words):
        ranks.setdefault(id(p["m"]), [p, 0.0])[1] += 1.0 / (60 + r)
    for r, (m, similarity) in enumerate(by_meaning):
        found = {"score": similarity, "m": m, "trouves": 0, "termes": terms}
        ranks.setdefault(id(m), [found, 0.0])[1] += 1.0 / (60 + r)
    return [passage for passage, _ in sorted(ranks.values(), key=lambda one: -one[1])]


def rank_chunks(pieces, df, mean, n, terms, count, min_terms):
    """Ranks pieces by relevance (BM25): the best `count`, which contain at least `min_terms` of the words searched."""
    scores = []
    for m in pieces:
        score, found = 0.0, 0
        for t in terms:
            tf = m["tf"].get(t, 0)
            if tf:
                found += 1
                idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
                score += idf * tf * 2.5 / (tf + 1.5 * (0.25 + 0.75 * m["longueur"] / mean))
        if score > 0 and found >= min(min_terms, len(terms)):
            scores.append({"score": score, "m": m, "trouves": found, "termes": terms})
    scores.sort(key=lambda x: -x["score"])
    return scores[:count]


RE_ROLE = re.compile(r"\[(?:moi|assistant)\] ")
# conversation -> (signature, pieces, df, mean): the index of ONE conversation, rebuilt only when it changes
THREAD = {}


def thread_chunks(ident):
    """The pieces of the conversation (kept messages + beginning archived by the summary), without walking the document
    folders: fast on every answer."""
    _m.conv_path(ident)  # checks the identifier
    f = ConversationRef(ident)
    try:
        sig = file_signature(f)
    except OSError:
        return [], collections.Counter(), 1.0
    cached = THREAD.get(ident)
    if cached and cached[0] == sig:
        return cached[1], cached[2], cached[3]
    pieces, error = file_chunks(f)
    df = collections.Counter()
    for m in pieces:
        df.update(m["tf"].keys())
    mean = (sum(m["longueur"] for m in pieces) / len(pieces)) if pieces else 1.0
    if (error or {}).get(REREAD):
        # read only in part: not cached, read again at the next answer
        return pieces, df, mean
    if len(THREAD) > 20:
        THREAD.clear()
    THREAD[ident] = (sig, pieces, df, mean)
    return pieces, df, mean


def thread_passages(ident, question, count=3, min_terms=1):
    """The passages of THIS conversation (archived beginning included) that answer the question: by words (BM25) and, when
    search by meaning is on, by meaning. The two rankings are merged (reciprocal ranks): a passage ranked well by one OR by
    the other comes up. Without search by meaning (or if it fails), words only."""
    try:
        pieces, df, mean = thread_chunks(ident)
    except ValueError:  # unknown conversation
        return []
    if not pieces:
        return []
    terms = set(words(question[:900]))
    by_words = rank_chunks(pieces, df, mean, len(pieces), terms, 8, min_terms) if terms else []
    sims = embeddings.similarities(ident, pieces, question[:900])
    if not sims:
        return by_words[:count]
    by_meaning = sorted(((s, i) for i, s in sims.items() if s >= embeddings.THRESHOLD), reverse=True)[:8]
    return fused(by_words, [(pieces[i], s) for s, i in by_meaning], terms)[:count]


RESULTS = {}  # conversation -> (signature, chunks, df, mean): the index of its tool results, rebuilt only when it changes
RESULT_CHUNK = 800  # characters of a chunk of a tool result


def split_result(text, source):
    """Chunks of about RESULT_CHUNK characters of a tool result, cut at line ends: an output seldom has paragraphs (split_text would keep it whole)."""
    chunks, current, size = [], [], 0
    for line in text.splitlines():
        while len(line) > RESULT_CHUNK:  # one very long line (minified file, JSON): cut by characters
            chunks.append(line[:RESULT_CHUNK])
            line = line[RESULT_CHUNK:]
        if size + len(line) > RESULT_CHUNK and current:
            chunks.append("\n".join(current))
            current, size = [], 0
        current.append(line)
        size += len(line) + 1
    if current:
        chunks.append("\n".join(current))
    return [{"source": source, "titre": "", "texte": c} for c in chunks if len(c.strip()) > 20]


def result_chunks(ident):
    """The tool results of this conversation, those still in it and those kept in full in its archive because they were cut to fit the window
    (ADR 0019, decision 5), as chunks with their word counts. Searched by words only, by « rappeler » with ici=true: the meaning of an output is
    its exact words (a name, an error, a number), and the vectors of the thread stay those of its messages."""
    _m.conv_path(ident)  # checks the identifier
    f = ConversationRef(ident)
    try:
        sig = file_signature(f)
    except OSError:
        return [], collections.Counter(), 1.0
    cached = RESULTS.get(ident)
    if cached and cached[0] == sig:
        return cached[1], cached[2], cached[3]
    c = f.read() or {}
    try:
        kept, complete = archive.results_of(ident, strict=True), True
    except OSError:
        kept, complete = [], False  # held an instant: searched without it, and not cached
    parts = kept + [
        (m.get("tool_name") or "", str(m.get("content") or ""))
        for m in c.get("messages", [])
        if m.get("role") == "tool" and m.get("content")
    ]
    chunks = []
    for name, text in parts:
        chunks += split_result(text, f"résultat de « {name} » (cette conversation)")
    df = collections.Counter()
    for m in chunks:
        m["tf"] = collections.Counter(words(m["texte"]))
        m["longueur"] = sum(m["tf"].values()) or 1
        df.update(m["tf"].keys())
    mean = (sum(m["longueur"] for m in chunks) / len(chunks)) if chunks else 1.0
    if not complete:
        return chunks, df, mean
    if len(RESULTS) > 20:
        RESULTS.clear()
    RESULTS[ident] = (sig, chunks, df, mean)
    return chunks, df, mean


def result_passages(ident, question, count=3):
    """The chunks of the tool results of this conversation that contain the words of the question (BM25)."""
    try:
        chunks, df, mean = result_chunks(ident)
    except ValueError:
        return []
    terms = set(words(question[:900]))
    return rank_chunks(chunks, df, mean, len(chunks), terms, count, 1) if chunks and terms else []


# Below this BM25 score a passage is not put back by itself (ADR 0019, decision 6: a close but wrong passage harms the answer). Measured on the
# corpus of tools/measure_recall.py: wrong passages reach 2.32 (one word in common), right ones go from 2.12 to 10.4; 2.5 drops every wrong one
# and 3 right ones out of 23. A passage found by meaning alone (« trouves » 0) has already passed the threshold of the embeddings.
# The thread recall only runs once the history overflows its room (`rappel_ici`): its index then has several chunks (eight or more on 4,096
# tokens), close to that corpus. On a conversation of three chunks every word is rare and a right passage can score below the threshold.
THREAD_MIN_SCORE = 2.5


def thread_recall(conv, step_sheet="", budget=1800, seen=None):
    """What was said earlier in THIS conversation and touches the last request, found by itself (without the model having to
    ask): a summary sheet or summary loses details, but the full text stays on disk. Returns (text for the prompt, number of
    passages). A "yes" or a "continue" is completed by the last answer and the current step.
    budget: characters of passages at most (the recalls of the thread and of the documents share part of the window:
    prompt_layout).
    seen: the messages that the request, fitted to the window, will really send (agent.ce_que_voit_le_modele); without
    them, the last six and the pinned ones.
    A passage already in front of the model is not put back; those of the messages that the fitting has just removed come
    before those of the archived beginning (ADR 0018)."""
    ident = conv.get("id")
    msgs = conv.get("messages", [])
    user_requests = [
        m["content"]
        for m in msgs
        if m.get("role") == "user" and m.get("content") and not str(m["content"]).startswith("[")
    ]
    if not ident or not user_requests:
        return "", 0
    question = user_requests[-1]
    precise = len(words(question)) >= 4
    if len(user_requests) >= 2:
        # the previous request of the person: a follow-up ("and for the other file?") keeps its subject (ADR 0019, decision 6)
        question = " ".join([question, user_requests[-2][:600]])
    if not precise:
        previous = next(
            (m["content"] for m in reversed(msgs[:-1]) if m.get("role") == "assistant" and m.get("content")), ""
        )
        question = " ".join([question, previous[:300], step_sheet])
    terms = set(words(question[:1200]))
    if not terms:
        return "", 0
    passages = [
        p
        for p in thread_passages(ident, question, 8, 2 if precise else 1)
        if p["trouves"] == 0 or p["score"] >= THREAD_MIN_SCORE
    ]
    if not passages:
        return "", 0
    if seen is None:
        # without better: the last exchanges are in the window
        seen = msgs[-6:] + [m for m in msgs[:-6] if m.get("epingle")]
    in_view = " ".join(" ".join(str(m.get("content") or "").split()) for m in seen)
    # still in the conversation: what is not seen, the fitting removed it
    removed = " ".join(" ".join(str(m.get("content") or "").split()) for m in msgs)

    def start(p):
        return " ".join(RE_ROLE.sub("", p["m"]["texte"]).split())[:60]

    kept = [p for p in passages if start(p) not in in_view]
    # stable sort: the ranking stays within each group
    kept.sort(key=lambda p: start(p) not in removed)
    kept = kept[:3]
    if not kept:
        return "", 0
    text = (
        "[Extraits de la conversation] "
        + _t(
            "Passages retrouvés plus tôt dans cette même conversation, en rapport avec la demande. Ils peuvent être hors sujet : ignore-les alors. "
            "Si un détail compte, appelle « rappeler » avec ici=true pour en voir davantage."
        )
        + "\n"
        + format_passages(kept, 500)[: max(0, int(budget))]
    )
    return text, len(kept)


def format_passages(passages, size=600):
    """Numbered excerpts, one per passage: source, title, the id to cite it by when it has one, who it comes from, and the
    text around the first searched word."""
    lines = []
    for i, p in enumerate(passages, 1):
        m, terms = p["m"], p["termes"]
        excerpt = " ".join(m["texte"].split())
        pos = min((excerpt.lower().find(t) for t in terms if excerpt.lower().find(t) >= 0), default=0)
        start = max(0, pos - 150)
        lines.append(
            "{}. {}{}{}{}\n   {}{}{}".format(
                i,
                m["source"],
                (" — " + m["titre"]) if m["titre"] else "",
                f" [{m['cite']}]" if m.get("cite") and " " not in m["cite"] else "",
                _origin(m),
                "…" if start else "",
                excerpt[start : start + size],
                "…" if start + size < len(excerpt) else "",
            )
        )
    return "\n\n".join(lines)


def _origin(m):
    """« (écrit par un modèle, 2026-12-20) »: the tier of a passage and its day, when they are known."""
    said = ", ".join(part for part in (provenance.label(m.get("tier", "")), m.get("date", "")) if part)
    return f" ({said})" if said else ""


def documents_state():
    """The readable documents put in docs/ or documents/ (name, number of parts), those that could not be read, and where
    to put them."""
    index_recall()
    files, read_counts = [], collections.Counter(m["source"] for m in RECALL["morceaux"])
    for f in recall_sources():
        if f.suffix.lower() in text_extraction.FORMATS:
            name = recall_label(f)
            files.append({"nom": name, "passages": read_counts.get(name, 0)})
    return {
        "dossiers": [f"{d}/" for d in DOCUMENT_FOLDERS],
        "formats": list(text_extraction.FORMATS),
        "fichiers": files,
        "erreurs": RECALL["erreurs"],
        "max": MAX_DOCUMENTS,
    }


def search_documents(query, count=8):
    """The search of the page: the most relevant passages {source, titre, extrait, conversation} (documents, notes, skills
    and old conversations)."""
    out = []
    for p in recall_passages(query, max(1, min(20, int(count)))):
        m, terms = p["m"], p["termes"]
        excerpt = " ".join(m["texte"].split())
        pos = min((excerpt.lower().find(t) for t in terms if excerpt.lower().find(t) >= 0), default=0)
        start = max(0, pos - 120)
        out.append(
            {
                "source": m["source"],
                "titre": m["titre"],
                "extrait": ("…" if start else "")
                + excerpt[start : start + 420]
                + ("…" if start + 420 < len(excerpt) else ""),
                "conversation": bool(m.get("conv")),
                "tier": m.get("tier", ""),
            }
        )
    return out


def recall_tool(query, count=5, conv_id="", ici=False):
    """The most relevant passages in docs/, skills/, the memories and the old conversations."""
    if not words(query):
        raise _m.ToolError(_t("Requête vide ou trop vague : donne quelques mots-clés."))
    try:
        count = max(1, min(10, int(count or 5)))
    except (TypeError, ValueError):
        count = 5
    pending = ""  # what is still being indexed of the project's files
    if ici and conv_id:
        # the messages of the thread and the tool results, in turn (a result cut to fit the window is kept in full: its
        # header sends here)
        thread, outs = thread_passages(conv_id, query, count), result_passages(conv_id, query, count)
        passages = (
            [p for pair in zip(thread, outs, strict=False) for p in pair] + thread[len(outs) :] + outs[len(thread) :]
        )
        passages = passages[:count]
    else:
        # the files of the project's folder (setting index_fichiers_projet, after M-7), taken in turn with the rest
        files, pending = project_index.recall_passages(conv_id, query, count)
        from . import projects

        asking = projects.of_conversation_id(conv_id)
        passages = project_index.merge(recall_passages(query, count, project=asking), files, count)
    notes = "" if ici else _memory_notes(query, conv_id, count)
    if not passages:
        return (
            notes
            or (
                _t("Aucun passage pertinent dans cette conversation.")
                if ici
                else _t("Aucun passage pertinent dans les documents ni dans les conversations enregistrées.")
            )
        ) + pending
    return (
        notes
        + format_passages(passages)
        + _t("\n\n(lis le document complet avec « lire » si un passage t'intéresse)")
        + (
            _t(" Quand ta réponse s'appuie sur un passage, écris son repère entre crochets juste après, tel quel.")
            if any(p["m"].get("cite") for p in passages)
            else ""
        )
        + (provenance.rule() if len({p["m"].get("tier") for p in passages} - {None}) > 1 or notes else "")
        + pending
    )


def _memory_notes(query, conv_id, count):
    """The durable notes that hold the words (P-4): every note of the store, not only those the core reads at each
    request; the user's and those of the conversation's project."""
    from . import memory_core, memory_metadata, projects

    found = memory_core.recalled(query, projects.of_conversation_id(conv_id), count)
    if not found:
        return ""

    def written_by(m):
        known = memory_metadata.provenance_of(m["id"]) or {}
        return provenance.label(provenance.of_author(known.get("author", "")))

    lines = "".join("- {} ({}) : {}\n".format(m["created"][:10], written_by(m), m["text"]) for m in found)
    return _t("Notes durables :\n") + lines + "\n"


def automatic_recalls(conv, r, budget=2200):
    """Passages from the documents and the old conversations linked to the last question, added to the prompt without the
    model having to ask for them (default "scenario" mode).
    Returns (text for the prompt, list of sources); empty when the setting is off or when nothing really linked exists.
    budget: characters of passages at most."""
    mode = r.get("rappels_auto", "scenario")
    if mode == "jamais" or (mode == "scenario" and not modes.default_recalls(r.get("mode"))):
        return "", []
    question = next(
        (
            m["content"]
            for m in reversed(conv["messages"])
            if m.get("role") == "user" and m.get("content") and not m["content"].startswith("[")
        ),
        "",
    )
    if len(question) < 15:
        return "", []
    from . import projects

    passages = recall_passages(
        question[:600], 4, exclude_conv=conv.get("id", ""), min_terms=2, project=projects.of_conversation(conv)
    )
    if not passages:
        return "", []
    sources = []
    for p in passages:
        if p["m"]["source"] not in sources:
            sources.append(p["m"]["source"])
    text = (
        _t(
            "\n\n# RAPPELS POSSIBLEMENT PERTINENTS (extraits automatiques des documents et des anciennes conversations ; ils peuvent être hors sujet : ignore-les alors, "
            "et ouvre le document avec « lire » si un détail compte)\n"
        )
        + format_passages(passages, 450)[: max(0, int(budget))]
        + "\n"
    )
    from . import prompt_injection

    # SECURITY-009: old conversations and documents are data; an injection in them is flagged and suspends the
    # automatic approval of this request
    text, found = prompt_injection.flag_block(text, "recall")
    if found:
        r["_injection_lue"] = prompt_injection.source_name("recall")
    return text, sources


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, PARTS_CACHE, RESULTS, THREAD)
