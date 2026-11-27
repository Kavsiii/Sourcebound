# Sourcebound

Product requirements · version 1

What it does, feature by feature. If a feature isn't on this list, it isn't in the build.

## Goal

Anyone at a plant can ask a question about the plant's documents and get an answer that cites the exact page. When the answer depends on a code (an alarm, a part number, a material grade), the answer also cites the document that explains that code. When the documents don't cover the question, it says so.

## Who uses it

- **People asking questions.** Plant staff who need an answer from the manuals, specs, datasheets, SOPs, QC plans and maintenance logs. The README's example is an operator whose conveyor shows alarm A922.
- **Whoever loads the documents.** Uploads and deletes the plant's files.
- **Visitors to the hosted demo.** Can ask questions about the preloaded sample documents. Cannot upload or delete.

The app has no accounts or roles. Anyone who can open it can do everything the deployment allows.

## Features

| Feature | Who uses it | Done when |
|---|---|---|
| Upload documents | Whoever loads documents | A PDF, DOCX, TXT or MD file appears in the Documents list with its page (or part) count and chunk count, and an "Indexed &lt;name&gt;" message shows. Uploading the same file again replaces the old copy. |
| Document summary and suggested questions | Everyone | Each document in the list shows a summary of at most 40 words. An empty chat offers up to four questions taken from the selected documents (or all documents). |
| Ask a question, get a cited answer | Everyone | The answer streams in with inline [n] markers. Each marker matches a source card that names the document, the page or part, the section, and a short excerpt. |
| Open the cited page | Everyone | Clicking a marker or a PDF source card opens the original PDF at that page, with the cited text highlighted where it can be found. |
| Code linking | Everyone | A question that names a code, or whose best matches mention one, also pulls in the document that defines that code, from any uploaded document. That source card is labelled "Defines &lt;code&gt;". On the eval set: questions naming a code 10/10, questions about a code a selected document only mentions 7/10. |
| Honest refusal | Everyone | When the documents don't hold the answer, the reply is exactly "I couldn't find this in the documents." and is labelled "Not found in documents". On the eval set: 6/6 unanswerable questions refused. |
| Limit the search to chosen documents | Everyone | Clicking documents in the list limits answers to them. "Clear filter (n)" searches everything again. |
| Follow-up questions | Everyone | A follow-up such as "how do I fix it?" is rewritten into a full question before searching. The rewritten text is shown in the inspector. |
| "How this answer was found" | Everyone (mostly developers) | Under each answer, an expander lists what each search stage found (meaning-based, keyword, combined, reranked, linked) with timings, and flags results only the keyword search found. |
| Chat history | Everyone | Up to 30 chats are kept in the browser. A chat can be started, switched to, renamed and deleted. |
| Delete a document | Whoever loads documents | After a confirm step, the document's search entries, stored file and summary are all removed. |
| Read-only demo mode | Demo visitors | With `READ_ONLY=true`, the upload area is replaced by a notice, delete buttons are hidden, and the server refuses uploads and deletes. |
| Warm-up notice | Everyone | While the search models load after a server start, a banner says so. It disappears once they are ready. |
| Retrieval quality gate | Developers | Every push to `main` and every pull request re-runs the eval. The build fails if the full pipeline finds the right source in its top 5 for less than 85% of questions. |

## Not in this version

- Scanned PDFs. There is no OCR; image-only PDFs are rejected with a message.
- Logins, accounts or roles.
- Chats shared across devices or people. Chat history lives only in the browser it was typed in.
- An in-app viewer for DOCX, TXT or MD sources. Their source cards show the excerpt instead.
- Questions that point at a log entry only by date ("the warning logged on 21 March") without naming the code. Known miss: 3 of 10 such eval questions.
- A held-out eval set. The code-linking rules were tuned while looking at the current eval, so its numbers are optimistic.
