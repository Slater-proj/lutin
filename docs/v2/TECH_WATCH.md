# Technology watch — what Lutin takes, copies or leaves (2026-12-04)

Asked by the maintainer: ten domains, each tool weighed against Lutin's rules: no runtime dependency (`dependencies = []`),
local first, small models, Windows and Linux, one SQLite store. Three outcomes: **integrate** (as an optional external engine
or binary, like ComfyUI today: when it is missing Lutin works as before), **copy the method** (rewritten in Lutin, no
dependency), **leave**. Project states are as known on the date above; they were not checked again online.

| Domain | Tool | State | Outcome | Why | Plan |
|---|---|---|---|---|---|
| Long-term memory | Mem0 | Active, Apache-2.0 | Copy the method | Facts drawn after each exchange, then add / update / delete / nothing: what versioned memory needs, and the scribe already runs after a turn. Integrating means about ten packages and a vector store | P-2 |
| | Zep | Open-source edition dropped, cloud service | Leave | Not local | — |
| | Graphiti | Active, Apache-2.0, needs Neo4j, FalkorDB or Kuzu | Copy one idea | A fact valid « from … until … » instead of being overwritten: two columns in SQLite. The graph database is not needed at Lutin's scale | P-2 |
| Vector memory | Qdrant | Active, Apache-2.0, server | Leave | A server to run for a few thousand passages per conversation | — |
| | LanceDB | Active, Apache-2.0, embedded | Leave (look again if a measure asks) | Binary dependency | — |
| | Chroma | Active, Apache-2.0 | Leave | Heavy dependency, no gain | — |
| | (ours) | — | Copy the method | Vectors as BLOBs in the store, cosine in Python, fused with the word search (rank fusion, already done); one index across conversations and projects instead of `donnees/embeddings/<id>.json` | P-7 |
| Relational memory | Neo4j | Community GPLv3, Java | Leave | Java, a server, a licence at odds with an embedded application | — |
| | (ours) | — | Copy the method | `entities` and `relations` tables with recursive CTEs when a walk is needed | P-2 |
| Code understanding | Tree-sitter | Very active, MIT, compiled grammars | Integrate as an option | Exact symbols, calls and imports in 30+ languages, where `project_map.py` reads Python and JavaScript with regular expressions. Never required: the expressions stay the fallback | E-6 |
| | SCIP | Active, Apache-2.0, one indexer per language | Leave for now | One toolchain per language to install | — |
| | LSIF | Superseded by SCIP | Leave | — | — |
| | Aider's repository map | Method | Copy the method | Rank files and symbols by how often they are referenced, so the most useful part of the map fits a small window | E-6 |
| Autonomous orchestration | LangGraph | Active, MIT, on LangChain | Copy the method (done) | Checkpoint per step, resume, approval as an interruption: L-1, L-2, L-3. The dependency would take the prompt out of Lutin's hands (ADR 0013) | done |
| | AutoGen | Maintenance mode, folded into Microsoft Agent Framework | Leave | End of life | — |
| | CrewAI | Active, MIT | Leave, keep one idea | « Role, goal, expected result » per agent for team mode; many agents on small local models cost much and do poorly | phase 7 |
| Document search | RAG | In place | Improve | Word and meaning recall, document passages, automatic recalls | P-7, P-8 |
| | LightRAG | Active, MIT | Copy the method, later | Two-level retrieval (entities, then themes) for questions over a whole set of documents; indexing calls the model on every chunk, so it can only be an optional background job | after 2.0 |
| | GraphRAG | Active, MIT | Leave | Indexing too costly in model calls on a local machine | — |
| Local inference | llama.cpp flash attention, q8_0 KV cache | Done | — | `llamacpp_engine/command_line.py`, with its safety checks | — |
| | Speculative decoding (`--model-draft`) | Available upstream | Integrate | 1.5 to 2.5 times faster on code with a small draft model of the same family; kept only when measured | E-5 |
| | MoE offload (`--n-cpu-moe`) | Available upstream | Integrate | Large mixture-of-experts models on an 8 to 12 GB card | E-5 |
| | Slot save and restore | Available upstream | Integrate | A long conversation resumes without reprocessing its prompt after a reload | E-5 |
| GPU acceleration | CUDA | — | Not Lutin's work | The engines' builds carry it; Lutin detects the card and picks the build (`machines`, `model_fit`) | — |
| | Quantisation | — | Copy the method | Advise a weight quantisation and a KV cache quantisation from the free memory (`performance_advice`, `model_fit`) | E-5 |
| Context | Context engineering | Lutin's strong point | Continue | Stable prefix (ADR 0013), shares (ADR 0019), progress sheet, summaries | P-4, P-6, L-6 |
| | Reranking | Missing | Integrate | A small reranker served by llama-server (`--reranking`); better passages in the window for small models. Optional, kept only when the memory benchmark says so | P-8 |
| | Compression (LLMLingua and others) | Needs PyTorch | Copy, extractive only | Keep the relevant sentences of long tool results | L-6 |
| Agent evaluation | RAGAS | Active, Apache-2.0 | Copy the metrics | Context precision and recall, faithfulness, on fixed fixtures (no model judge in CI) | P-5 |
| | DeepEval | Active, Apache-2.0 | Leave | Overlaps the evaluation suite | — |
| | Own benchmarks | In place (`tests/eval`, 35 tasks, CI) | Extend | Retrieval scenarios (P-5), small-model scenarios | P-5 |

Nothing here breaks `dependencies = []`: what is integrated is an optional engine or binary, found or installed like the
others, and its absence changes nothing.
