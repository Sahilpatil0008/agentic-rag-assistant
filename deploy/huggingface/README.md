---
title: Agentic RAG Research Assistant
emoji: 🔎
colorFrom: green
colorTo: gray
sdk: docker
app_port: 7860
startup_duration_timeout: 1h
short_description: Local-model research agent with checked citations
---

# Agentic RAG Research Assistant

Plans a research question, searches documents, SQL tables and the web, retries weak searches, and checks every claim
against its source. The trained models run inside this Space. No model API key is used.

- **One shared workspace.** There is no login: everyone who can open this Space sees the same files and questions. Keep
  the Space private if you upload real documents.
- **Storage is temporary.** Uploaded files and history are erased when the Space restarts or goes to sleep.
- **Speed depends on the hardware.** On the default 2-core CPU a question can take several minutes. A GPU is much faster.
