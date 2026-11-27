# Sourcebound

App flow · every journey

What happens when someone clicks, which screen comes next, and where they land when something goes wrong. There is one screen; panels open and close on it.

## The screen

- **Header:** app name, backend health dot, "New chat" button (once the chat has messages), "Chats" menu, theme toggle (light, dark, system). Below 1024 px wide, a button opens the Documents panel.
- **Status banner:** shown only while the backend is unreachable or its search models are still loading.
- **Documents panel (left):** upload area (or a read-only notice), then the list of documents.
- **Chat (centre):** messages, then the question box.
- **Source viewer (right):** the original PDF at the cited page. Side by side at 1280 px and wider; an overlay below that.

## Main path

Open the app › Upload documents, or pick from the list › Type a question and press Enter › Answer streams in with [n] markers, then source cards › Click a marker › Original PDF opens at the cited page, cited text highlighted

## From the documents panel

| Start | Then | Ends |
|---|---|---|
| Drop files on the upload area, or click it | Each file is queued and indexed one at a time | "Indexed &lt;name&gt;" message; the document appears in the list with summary, page or part count, chunk count, and code counts |
| Click a document | It is highlighted and added to the filter | Questions now search only the highlighted documents; "Clear filter (n)" appears |
| Click "Clear filter (n)" | Filter is emptied | Questions search every document again |
| Hover a summary or the code-count badge | Tooltip opens | Full summary, or what "linked codes" means |
| Click the bin icon on a document | "Delete &lt;name&gt;?" dialog | On Delete: document, its stored file and summary are removed; "Document deleted." message. On Cancel: nothing changes |

## From the chat

| Start | Then | Ends |
|---|---|---|
| Empty chat | Up to four suggested questions show (from the selected documents, or all) | Clicking one asks it |
| Type a question, press Enter (Shift+Enter for a new line) or click Send | The answer streams in; source cards appear when it finishes | Answer labelled "Grounded in sources" with source cards below it, or "Not found in documents" |
| Click Stop while an answer streams | Streaming stops | The partial answer stays in the chat |
| Click an inline [n] marker | PDF source: viewer opens at that page. Other formats: the page scrolls to that source card | The excerpt is on screen |
| Click a PDF source card | Viewer opens at that page | Cited text highlighted where it can be matched; zoom and page arrows available |
| Press Escape, or click Close in the viewer | Viewer closes | Back to the chat |
| Press "/" anywhere outside a text box | Question box gets focus | Ready to type |
| Click "How this answer was found" | Expander opens | What was searched (and whether the follow-up was rewritten), each stage's results, linked definitions, timings |
| Ask a follow-up ("how do I fix it?") | The last six turns are sent along; the server rewrites the follow-up into a full question | Answer to the rewritten question; the inspector shows the rewritten text |

## From the Chats menu

| Start | Then | Ends |
|---|---|---|
| "New chat" (menu or header) | A blank chat opens | Empty chat with suggested questions |
| Click a past chat | It becomes the active chat | Its messages show |
| "Rename current chat" | Rename dialog | New title saved |
| "Delete current chat" | "Delete this chat?" dialog | On Delete: chat removed, blank chat shown |

Chats are saved in this browser only, up to 30 chats and 200 messages each. The first question names a new chat.

## When something goes wrong

| Problem | What the person sees | Where they land |
|---|---|---|
| Backend unreachable | Banner: "Connecting to the Sourcebound backend…" | Banner stays until the backend answers `/health` |
| Models still loading after a server start | Banner: first-time setup, about 20 to 60 seconds | Banner disappears when ready; questions still work, the first is slower |
| Unsupported file type dropped | "n files skipped — supported: PDF, DOCX, TXT, MD." | Supported files in the same drop still upload |
| Empty file | Error on that file in the queue: "&lt;name&gt;: empty file." | Other files keep uploading; the error stays visible |
| Scanned PDF with no text | Error on that file: it appears to be scanned images, OCR isn't supported, export a text-based PDF | File is not stored; other files keep uploading |
| Upload or delete on the read-only demo | Upload area replaced by "Read-only demo: sample factory documents are preloaded…"; no delete buttons. The server returns 403 if called directly | Person can still select documents and ask |
| Question the documents don't answer | "I couldn't find this in the documents." labelled "Not found in documents" | Person can rephrase or select other documents |
| Answer stream fails | Error message pops up; the reply shows "⚠️ &lt;error&gt;" | Person can ask again |
| Primary LLM rate-limited or down | Nothing visible; the router falls back to Gemini Flash, then Gemini Flash Lite | Answer arrives, possibly slower |
| Follow-up rewrite fails | Nothing visible; the original question is searched as typed | Answer arrives |
| Summary generation fails at upload | Document shows no summary | Document is still searchable |
| Original file missing on the server | Viewer: "Couldn't load the original file." | Source card excerpt is still readable in the chat |
| Delete fails | "Delete failed: &lt;reason&gt;" | Document stays in the list |
