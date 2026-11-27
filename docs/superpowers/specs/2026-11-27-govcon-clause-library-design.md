# Sourcebound for GovCon — Solicitation Q&A + FAR/DFARS Clause Expansion

**Date:** 2026-11-27
**Status:** Approved design, pending implementation plan
**Track:** Founder / startup

## 1. Why this niche

Sourcebound is re-focused on **small federal contractors** answering questions about
government solicitations (RFPs/RFQs) from SAM.gov.

- **Exact-match heavy domain.** Solicitations reference clauses by number
  (`52.204-21`, `252.204-7012`). This is the case where Sourcebound's BM25 + RRF +
  rerank pipeline measurably beats dense-only retrieval.
- **Free, legally clean data.** SAM.gov Opportunities API exposes solicitation
  attachments; FAR (48 CFR Ch. 1) and DFARS (48 CFR Ch. 2) are public domain via the
  eCFR API.
- **Pricing gap.** Funded incumbents (GovDash, Sweetspot) sell enterprise contracts;
  small businesses are underserved by a self-serve tool.
- **Reachable buyers.** APEX Accelerators, GovCon LinkedIn community.

Rejected alternatives (ranked research, 2026-11-27): aviation ADs (smaller market),
repair-shop TSBs (OEM manual licensing), insurance wordings, construction specs
(Procore/Autodesk/Trunk Tools), building codes (ICC litigation risk), security
questionnaires, HOA docs, tax research, FDA/QMS (all crowded).

Also considered (2026-11-27): **India GST / income-tax notice decoder.** Strongest
founder-market fit and a timely hook (Income-tax Act 2025 renumbering, live since
1 Apr 2026), and the clause-expansion design ports ~1:1. Deferred because of: free
government competitor (Kar Saathi), low per-user willingness to pay, unauthorized-
practice-of-law risk, scattered PDF-only data with conflicting old↔new section
mappings, and PII-laden notices (DPDP Act) for the eval set. Revisit after GovCon v1;
the same architecture applies.

Also considered (2026-11-27): **India citizen paperwork navigator** (lost-certificate
police report → affidavit → duplicate from board; passport renewal; Form 16 / old vs
new regime). Real gap: official bots (Passport Seva, Kar Saathi, Samadhan Didi) each
cover one agency, none chains a multi-agency journey. Deferred because of: MeitY/DIC
tender (Nov 2026) for a horizontal AI citizen-services platform, near-zero consumer
willingness to pay for information, per-state × per-board rule variation that makes it
a content-ops business, and commodity regime calculators (Form 16 → Form 130 rename
from TY 2026-27 is only a temporary hook). Best as a narrow one-state portfolio demo.

## 2. Scope

**In scope (v1):**
1. One-time FAR Part 52 + DFARS Part 252 clause library built from eCFR.
2. Detection of clause numbers cited by an uploaded solicitation.
3. Retrieval scoped to a solicitation automatically includes the clauses it cites.
4. Source-labeled prompts so answers distinguish solicitation text from clause text.
5. UI: regulation citation cards with an eCFR link; clause-count line on doc cards.
6. A GovCon eval proving the lift of scoped clause expansion.

**Out of scope (v1):** compliance-matrix extraction, SAM.gov opportunity search,
FAR Parts 1–51, agency supplements (GSAR, AFARS, etc.), automatic library refresh,
historical clause versions, auth/multi-tenancy, billing.

## 3. Architecture

Approach A (chosen): **pre-indexed clause library, scoped per solicitation.**
Reuses the existing chunk → embed → Qdrant → BM25 path and the existing `doc_ids`
retrieval filter (`app/retrieval/store.py:_doc_filter`). No new services.

```
build_clause_library.py ──eCFR XML──▶ clause docs (source_type="regulation")
                                         │  upsert via existing store/BM25
                                         ▼
                               data/meta/clause_index.json
                                         ▲
upload RFP ─▶ ingest_file ─▶ regex clause refs ─▶ sidecar: cited_clauses / unresolved
                                         │
ask(doc_ids=[rfp]) ─▶ expand doc_ids += cited clause doc_ids ─▶ hybrid_rerank ─▶ answer
```

## 4. Components

### 4.1 Clause library builder — `backend/scripts/build_clause_library.py`
- Read `latest_amended_on` for title 48 from
  `https://www.ecfr.gov/api/versioner/v1/titles.json`.
- Fetch `https://www.ecfr.gov/api/versioner/v1/full/{date}/title-48.xml?part=52` and
  `?part=252`. The endpoint **requires a compression-accepting request**
  (`Accept-Encoding: gzip`; `curl --compressed`).
- Parse `DIV8 TYPE="SECTION"` elements with stdlib `xml.etree.ElementTree`.
  Clause number = the `N` attribute; title = `<HEAD>` text minus the number.
- Each clause becomes one document:
  - `doc_id = uuid5(NAMESPACE, "clause:" + clause_no)` (stable across rebuilds)
  - `doc_name = "FAR 52.204-21 Basic Safeguarding of ..."` / `"DFARS 252.204-7012 ..."`
  - `source_type = "regulation"`, `section = clause_no`, single pseudo-page `page=1`
  - Long clauses (e.g. `52.212-5`) are split by the existing chunker.
- Rebuild = delete existing regulation docs by doc_id, then upsert; call
  `bm25.invalidate()`.
- Write `data/meta/clause_index.json`:
  `{"ecfr_date": "...", "clauses": {"52.204-21": {"doc_id": "...", "title": "...", "date": "NOV 2021"}}}`
  (`date` = the `(MON YYYY)` in the clause's `<HD1>` header, `null` if absent).
- Any eCFR fetch/parse failure aborts with a non-zero exit (offline script; no partial
  library written).

### 4.2 Clause reference extraction — new `app/ingestion/clauses.py`
- `extract_clause_refs(text) -> dict[str, str | None]`: clause number → cited date.
  Clause pattern `(?<![\d.])(52\.\d{3}-\d{1,3}|252\.\d{3}-\d{4})\b`; date = first
  `\(([A-Z]{3}) (\d{4})\)` within ~200 chars after the match on the same line, else
  `None`. If a clause appears multiple times, the first non-null date wins.
- `load_clause_index() -> dict | None`: reads `clause_index.json`; `None` if absent.
- `resolve(refs, index) -> (cited: list[{clause, doc_id, title, cited_date}], unresolved: list[str])`.
- `resolve_scope(doc_ids) -> Scope` and `annotate_versions(...)` — see 4.4 / 4.6.

### 4.3 Ingest hook — `app/service.py:ingest_file`
After `docmeta.generate_meta` (which rewrites the sidecar and writes nothing on LLM
failure): join page text, `extract_clause_refs`, `resolve` against the index, and
persist `cited_clauses` + `unresolved_clauses` with a new merge-on-write helper
`docmeta.update_meta(doc_id, **fields)` (read existing JSON or `{}`, update, write).
Order matters: clause fields are written **after** `generate_meta` so they are not
clobbered. If the index is missing, all refs go to `unresolved_clauses`. Ingest
never fails because of clause handling.

### 4.4 Retrieval scope — the rule

`regulation` chunks are only ever searched when something in scope cites them:

| `req.doc_ids` | Searched |
|---|---|
| list (user selected docs) | those docs **+** clauses they cite |
| `null` (nothing selected) | every non-regulation doc **+** clauses cited by **any** uploaded doc |

`app/ingestion/clauses.py:resolve_scope(doc_ids) -> Scope(doc_ids, clause_ids, cited_dates)`:
- list → read each doc's sidecar; `clause_ids` = union of their `cited_clauses` doc_ids.
- `null` → scan all sidecar JSON files in the meta dir; `clause_ids` = union over all.
- `cited_dates` = `{clause_no: cited_date}` across the scoped sidecars (a clause with
  conflicting dates across docs is dropped from the map → no version note).

Filter plumbing: `retrieve()`, `retrieve_traced()`, `dense_search()` and
`bm25_search()` gain `clause_ids: list[str] | None = None`. `store._doc_filter`:
- `doc_ids` given → `doc_id ∈ doc_ids ∪ clause_ids` (existing `MatchAny`).
- `doc_ids` None → `should=[ Filter(must_not=[source_type == "regulation"]), doc_id ∈ clause_ids ]`
  (just the `must_not` when `clause_ids` is empty).

BM25 applies the same predicate in its post-scoring filter loop. Consequence: the
existing generic evals (`run_eval.py`, `run_multiturn_eval.py`, which pass no
doc_ids, over docs citing no clauses) never see library chunks. BM25 IDF is still
computed over the whole corpus, so their numbers may shift slightly once a library
exists; re-run them after the build and record what they show.

### 4.5 Ask path — `app/api/main.py` (`/ask`, `/ask/stream`)
Both endpoints call `resolve_scope(req.doc_ids)` once and pass `doc_ids` +
`clause_ids` to retrieval; `cited_dates` is used for version notes (4.6).

### 4.6a Documents listing — `app/retrieval/store.py:list_documents`
`scroll_all_chunks` gains an `exclude_regulation: bool` flag (Qdrant `must_not`
filter); `list_documents` uses it, so `/documents` neither shows nor scans the
clause library. `DocumentInfo` gains `cited_clauses: list[dict] = []` and
`unresolved_clauses: list[str] = []`, merged from the sidecar like `summary`.

### 4.6 Generation — `app/generation/answer.py`
Each numbered source in the `SOURCES` block is labeled by type:
`[n] (Solicitation: <doc_name> p.<page>)` or `[n] (Clause: FAR 52.204-21)`.
System prompt adds one rule: attribute statements to the solicitation or to the
clause explicitly; never present clause text as a solicitation requirement unless
the solicitation cites that clause.

**Version mismatch:** after citations are collected (sync: before returning;
stream: before the `done` frame), `annotate_versions(citations, scope.cited_dates,
index)` checks each `regulation` citation: scoped `cited_date` (from `Scope`) vs
library `date` (clause index). If both exist and differ, the citation carries `version_note` (e.g. "RFP cites NOV 2021; library text
is current eCFR as of 2026-11-19") which the UI shows on the card. Historical
versions are not indexed.

### 4.7 Frontend
- `lib/api.ts`: `source_type` union adds `"regulation"`; `DocumentInfo` adds
  `cited_clauses`, `unresolved_clauses`; `Citation` adds optional `version_note`.
- `components/MessageBubble.tsx`: `regulation` citations open a snippet card with an
  **"Open on eCFR"** link → `https://www.ecfr.gov/current/title-48/section-{clause}`
  (clause from `section`), not the PDF viewer.
- `components/DocumentsPanel.tsx`: solicitation cards show
  "Cites N clauses · M linked"; tooltip lists unresolved clause numbers.

## 5. Error handling

| Condition | Behavior |
|---|---|
| Library not built | `resolve_scope` returns empty `clause_ids`; ingest marks all refs unresolved; app works as today. |
| eCFR down during build | Script exits non-zero; existing library untouched. |
| Solicitation cites a clause not in library (agency supplement, typo) | Listed in `unresolved_clauses`; no crash. |
| Clause date in RFP ≠ library date | `version_note` on the citation. |

## 6. Evaluation — `backend/eval/govcon_dataset.json`, `backend/eval/run_govcon_eval.py`

- **Corpus:** 3 real public SAM.gov solicitations (PDFs committed to
  `backend/eval/govcon_docs/`, downloaded manually; source notice IDs recorded in the
  dataset) + the clause library.
- **30 questions, 4 types:**
  - RFP-only facts (due date, set-aside, NAICS, page limits)
  - Clause-only content ("What does 52.204-21 require for ...")
  - Combined ("Does this RFP require DFARS 252.204-7012, and what must we do?") —
    gold = RFP page **and** clause
  - Unanswerable (must refuse)
- **Case format:** `{"id", "type", "question", "doc", "gold_substrings": [...]}` —
  one span for single-source types, two (RFP span + clause span) for combined.
  `doc` = solicitation filename; its doc_id is the scope. Unanswerable cases have
  `"unanswerable": true` and are scored for refusal (needs an LLM key; skipped
  without one).
- **Metric:** rank of each gold span = first top-5 chunk containing it
  (`run_eval.py:_first_hit_rank`). Hit@5 = **all** spans found; RR = 1 / max(ranks)
  (0 if any missing).
- **Configurations compared:**
  1. Solicitation only — `doc_ids=[rfp]`, `clause_ids=[]`
  2. Library, unscoped — `doc_ids=[rfp] + all clause doc_ids`
  3. Library scoped to cited clauses (**Sourcebound**) — `resolve_scope([rfp])`
- **Corpus acquisition:** RFP PDFs are fetched from public SAM.gov notices (via the
  Opportunities API with a free key, or the notice page's public attachment link). If
  neither is reachable from the build environment, the user supplies 3 PDFs.
- **Library build cost:** one-time; thousands of chunks embedded on CPU (minutes).
- Results written to `backend/eval/results_govcon.md`.
- **Success criterion:** config 3 beats config 2 on MRR for clause and combined
  questions; combined questions are only answerable with the library (config 1 fails
  them).

## 7. Tests — `backend/tests/test_clauses.py`

- `extract_clause_refs` finds `52.204-21` and `252.204-7012`; does not emit
  `52.204-70…` from `252.204-7012`; ignores `152.204-21` and decimals like `1.52.204`.
- `resolve_scope`: doc with sidecar `cited_clauses=[X]` → `clause_ids` contains X;
  missing sidecar → empty `clause_ids`; `None` → union over all sidecars;
  conflicting `cited_date`s → clause dropped from `cited_dates`.
- `docmeta.update_meta` merges without dropping `summary`/`questions`.
- `annotate_versions`: differing dates → `version_note` set; equal/missing → `None`.
- Tests use a temp meta dir (monkeypatched `upload_dir`); no Qdrant or models needed.

## 8. Docs

README + GUIDE.md: new GovCon section — positioning, library build command
(`python scripts/build_clause_library.py`), eval table.
