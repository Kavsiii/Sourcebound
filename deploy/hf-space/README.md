---
title: Sourcebound API
emoji: 📑
colorFrom: indigo
colorTo: gray
sdk: docker
app_port: 7860
pinned: false
---

# Sourcebound API (read-only demo)

FastAPI backend for [Sourcebound](https://github.com/Kavsiii/Sourcebound), a factory
knowledge copilot: hybrid retrieval (bge-large + BM25 + RRF + bge-reranker) plus code
linking over a plant's manuals, specs, datasheets, SOPs and maintenance logs, with
page-level citations.

Built from the GitHub repo by this Space's Dockerfile. Vectors live in Qdrant
Cloud; uploads and deletes are disabled (`READ_ONLY=true`).

Space secrets: `GROQ_API_KEY`, `GEMINI_API_KEY`, `GOOGLE_API_KEY`, `QDRANT_URL`,
`QDRANT_API_KEY`, `CORS_ORIGINS` (the Vercel frontend URL).
