"""Two conversations of the screenshots, in both languages: a small page Lutin made beside the chat, and the report of a deep research.

Used by `captures.py --seed`, in the temporary folder of the demonstration. The sites are invented (`.example`)."""

import secrets
import time

PAGE = """<!doctype html>
<html lang="{lang}">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
  :root {{ --ink: #14342b; --soft: #6b8f82; --leaf: #2fc08f; --paper: #f5faf7; }}
  * {{ box-sizing: border-box; margin: 0; }}
  body {{ padding: 32px; background: var(--paper); color: var(--ink); font: 16px/1.5 system-ui, sans-serif; }}
  h1 {{ font-size: 26px; letter-spacing: -.02em; }}
  p {{ color: var(--soft); }}
  .years {{ display: flex; gap: 8px; margin: 24px 0; }}
  button {{ padding: 8px 18px; border: 1px solid #cfe3da; border-radius: 999px; background: #fff; color: inherit; font: inherit; cursor: pointer; }}
  button[aria-pressed=true] {{ border-color: var(--ink); background: var(--ink); color: #fff; }}
  .total {{ font-size: 48px; font-weight: 700; letter-spacing: -.03em; }}
  .chart {{ display: grid; grid-template-columns: repeat(12, 1fr); gap: 8px; align-items: end; height: 260px; margin-top: 24px; }}
  .bar {{ display: grid; gap: 6px; justify-items: center; align-content: end; height: 100%; font-size: 12px; color: var(--soft); }}
  .bar i {{ width: 100%; border-radius: 8px 8px 3px 3px; background: var(--leaf); transition: height .5s cubic-bezier(.2,.8,.2,1); }}
  .bar.top i {{ background: #ff9f5a; }}
</style>
<h1>{title}</h1>
<p>{lead}</p>
<div class="years"></div>
<div class="total"></div>
<p>{unit}</p>
<div class="chart"></div>
<script>
  const PHOTOS = {{
    2024: [42, 38, 61, 95, 130, 148, 290, 312, 120, 88, 51, 140],
    2025: [55, 47, 72, 118, 122, 176, 344, 268, 134, 97, 60, 162],
    2026: [61, 52, 90, 104, 151, 203, 318, 401, 156, 110, 74, 188],
  }};
  const MONTHS = "{months}".split(" ");
  const years = document.querySelector(".years");
  const chart = document.querySelector(".chart");
  function show(year) {{
    const counts = PHOTOS[year], most = Math.max(...counts);
    document.querySelector(".total").textContent = counts.reduce((a, b) => a + b).toLocaleString("{lang}");
    for (const button of years.children) button.setAttribute("aria-pressed", button.textContent === String(year));
    chart.replaceChildren(...counts.map((count, at) => {{
      const bar = document.createElement("div");
      bar.className = "bar" + (count === most ? " top" : "");
      bar.innerHTML = `<span>${{count}}</span><i style="height:${{(200 * count) / most}}px"></i><span>${{MONTHS[at]}}</span>`;
      return bar;
    }}));
  }}
  for (const year of Object.keys(PHOTOS)) {{
    const button = document.createElement("button");
    button.textContent = year;
    button.onclick = () => show(year);
    years.append(button);
  }}
  show(2026);
</script>
</html>
"""

SCENES = {
    "fr": {
        "page": {
            "ask": "Fais-moi une petite page qui montre combien de photos j'ai prises chaque mois, année par année.",
            "title": "Mes photos, mois par mois",
            "lead": "Le mois le plus riche est en orange.",
            "unit": "photos cette année-là",
            "months": "Jan Fév Mar Avr Mai Juin Juil Août Sep Oct Nov Déc",
            "answer": "La page est ouverte à côté : choisis une année pour voir ses douze mois, le plus riche ressort en orange. "
            "Tu peux surligner un passage pour le faire changer, ou l'enregistrer dans ton dossier.",
        },
        "research": {
            "ask": "Quelle haie planter pour nourrir les oiseaux du jardin tout l'hiver ?",
            "title": "Une haie qui nourrit les oiseaux tout l'hiver",
            "summary": "- **Mélange cinq arbustes au moins** : leurs baies mûrissent d'août à février [1][3].\n"
            "- L'aubépine et le houx portent encore des fruits en janvier [1].\n"
            "- Plante de novembre à mars, et ne taille qu'à la fin de l'hiver [4].",
            "parts": (
                (
                    "Quels arbustes gardent leurs baies en hiver ?",
                    "Le **houx** et l'**aubépine** gardent leurs fruits jusqu'en janvier [1]. Le lierre prend la suite : ses baies mûrissent "
                    "en février, quand il n'y a plus rien d'autre [2].",
                ),
                (
                    "Comment composer la haie ?",
                    "Une haie de cinq espèces reçoit deux fois plus d'oiseaux qu'une haie d'une seule [3]. Alterne un arbuste persistant "
                    "et deux arbustes à baies.",
                ),
                (
                    "Quand planter et tailler ?",
                    "Plante à racines nues de novembre à mars, hors gel [4]. Taille à la fin de février : plus tôt, tu coupes la nourriture ; "
                    "plus tard, tu déranges les nids [4].",
                ),
            ),
            "pages": (
                (
                    0,
                    "oiseaux.example",
                    "Les baies de l'hiver",
                    "Le houx et l'aubépine gardent leurs fruits jusqu'en janvier.",
                ),
                (
                    0,
                    "lierre.example",
                    "Le lierre, dernier garde-manger",
                    "Les baies du lierre mûrissent en février, quand il n'y a plus rien d'autre.",
                ),
                (
                    1,
                    "haies.example",
                    "Compter les oiseaux d'une haie",
                    "Une haie de cinq espèces reçoit deux fois plus d'oiseaux qu'une haie d'une seule espèce.",
                ),
                (
                    2,
                    "jardin.example",
                    "Planter une haie champêtre",
                    "Plantez à racines nues de novembre à mars, hors gel. Taillez à la fin de février.",
                ),
            ),
        },
    },
    "en": {
        "page": {
            "ask": "Make me a small page that shows how many photos I took each month, year by year.",
            "title": "My photos, month by month",
            "lead": "The busiest month is in orange.",
            "unit": "photos that year",
            "months": "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec",
            "answer": "The page is open beside: pick a year to see its twelve months, the busiest one stands out in orange. "
            "You can highlight a passage to have it changed, or save the page in your folder.",
        },
        "research": {
            "ask": "Which hedge should I plant to feed the garden birds all winter?",
            "title": "A hedge that feeds the birds all winter",
            "summary": "- **Mix at least five shrubs**: their berries ripen from August to February [1][3].\n"
            "- Hawthorn and holly still bear fruit in January [1].\n"
            "- Plant from November to March, and prune only at the end of winter [4].",
            "parts": (
                (
                    "Which shrubs keep their berries in winter?",
                    "**Holly** and **hawthorn** keep their fruit until January [1]. Ivy takes over: its berries ripen in February, when "
                    "nothing else is left [2].",
                ),
                (
                    "How to compose the hedge?",
                    "A hedge of five species receives twice as many birds as a hedge of one [3]. Alternate one evergreen and two shrubs "
                    "with berries.",
                ),
                (
                    "When to plant and prune?",
                    "Plant bare roots from November to March, out of frost [4]. Prune at the end of February: earlier, you cut the food; "
                    "later, you disturb the nests [4].",
                ),
            ),
            "pages": (
                (0, "birds.example", "The berries of winter", "Holly and hawthorn keep their fruit until January."),
                (
                    0,
                    "ivy.example",
                    "Ivy, the last larder",
                    "The berries of ivy ripen in February, when nothing else is left.",
                ),
                (
                    1,
                    "hedges.example",
                    "Counting the birds of a hedge",
                    "A hedge of five species receives twice as many birds as a hedge of one species.",
                ),
                (
                    2,
                    "garden.example",
                    "Planting a country hedge",
                    "Plant bare roots from November to March, out of frost. Prune at the end of February.",
                ),
            ),
        },
    },
}

PAGE_CONVERSATION, RESEARCH_CONVERSATION = "c0dec0de", "bee5bee5"


def _held(store, ident, scene, kind, content, answer):
    """The conversation of a scene, with the creation Lutin made in it."""
    from lutin import creations

    now = time.strftime("%Y-%m-%dT%H:%M:%S")
    conversation = {"id": ident, "titre": scene["title"], "date": now, "maj": now, "travail": "principal"}
    store.write({**conversation, "messages": [{"role": "user", "content": scene["ask"]}]})
    made = creations.create(ident, kind, scene["title"], content, "lutin", scene["ask"])
    arguments = {"titre": scene["title"], "type": "page" if kind == "page" else "document"}
    messages = [
        {"role": "user", "content": scene["ask"]},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [{"function": {"name": "creation", "arguments": arguments}}],
        },
        {"role": "tool", "tool_name": "creation", "content": creations.told(made, 1, scene["title"])},
        {"role": "assistant", "content": answer},
    ]
    store.write({**conversation, "messages": messages})
    return made


def seed(language):
    """The two conversations, in the data folder of the environment."""
    from lutin import research, research_steps, store

    page, asked = SCENES[language]["page"], SCENES[language]["research"]
    words = {name: page[name] for name in ("title", "lead", "unit", "months")}
    _held(store, PAGE_CONVERSATION, page, "page", PAGE.format(lang=language, **words), page["answer"])

    pages = [
        {"n": number, "part": part, "url": f"https://{site}/", "title": title, "site": site, "date": "", "text": text}
        for number, (part, site, title, text) in enumerate(asked["pages"], 1)
    ]
    parts = []
    for question, text in asked["parts"]:
        checks = [
            {"claim": claim, "sources": cited, "verdict": "supported", "sites": len(cited)}
            for claim, cited in research_steps.claims(text)
            if cited
        ]
        parts.append(
            {
                "question": question,
                "query": question,
                "searches": [question],
                "text": text,
                "empty": False,
                "checks": checks,
                "checked": True,
            }
        )
    now = time.strftime("%Y-%m-%dT%H:%M:%S")
    state = {
        "id": secrets.token_hex(4),
        "conversation": RESEARCH_CONVERSATION,
        "question": asked["ask"],
        "title": asked["title"],
        "depth": "normal",
        "sources": {"web": True, "documents": False},
        "state": "done",
        "parts": parts,
        "pages": pages,
        "summary": asked["summary"],
        "closed": True,
        "seconds": 412.0,
        "read_seconds": 38.0,
        "created": now,
        "updated": now,
        **dict.fromkeys(("why", "error", "now", "preview", "creation"), ""),
        "direct": False,
        "notes": [],
    }
    report, known = research_steps.report(state, time.strftime("%d/%m/%Y"))
    for read in pages:
        read["cited"] = known.get(read["n"], 0)
    spoken = research_steps.spoken(asked["summary"])
    state["creation"] = _held(store, RESEARCH_CONVERSATION, asked, "document", report, spoken)
    research._save(state)
