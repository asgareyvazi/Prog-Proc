# Prog-Proc

Prog-Proc is a standalone, offline-first Windows desktop application for creating and controlling English-language drilling programs and operational procedures.

## Version 1 product boundary

Prog-Proc provides:

- structured Drilling Program and Procedure authoring;
- configurable generic templates;
- manual input and controlled extraction from CSV, Excel, PDF, and Word sources;
- revision, review, approval, and append-only audit history;
- provenance linking values and decisions to their sources;
- deterministic engineering calculations only where required to author a program;
- controlled DOCX and PDF output;
- a Windows 10/11 64-bit installer.

Prog-Proc does not provide Daily Drilling Report entry, NPT lifecycle management, real-time monitoring, an AI assistant, or a general-purpose drilling calculation suite. Legacy implementations of some excluded capabilities remain in the repository for now, but they are not part of the Prog-Proc product surface and must not be expanded.

## Public identity and compatibility

The supported desktop command is `prog-proc`. The historical `drillintel-ui` launcher, `drilling-intelligence` distribution name, and `drilling_intelligence` Python package remain temporarily available as compatibility surfaces while the product is packaged for Windows. New UI text, documentation, shortcuts, and installer assets must use the Prog-Proc name.

## Data and deployment

The application is single-user and local-first. SQLite is the system of record. Project documents, extracted values, revisions, approvals, audit events, and provenance remain on the user's machine unless the user explicitly exports a document.
