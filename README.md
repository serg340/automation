# Document Workflow Automation

Offline demonstration of document deduplication, reliable imports and stable event identity. All cases, messages, documents and identifiers are synthetic.

## What the demo shows

- SHA-256 content deduplication: three messages reference two distinct document contents.
- Idempotent imports: a second run preserves SQLite bytes and the generated dashboard.
- Stable event UUIDs: editing an event does not change its identity.
- Conflicting message IDs are rejected; SQLite foreign keys protect relationships.

## Run locally

Python 3.10+; standard library only. No credentials, accounts or network access are required.

```bash
python -B demo.py --output demo-output
python -B -m unittest -v
```

Open `demo-output/dashboard.html` in your browser. A pre-generated synthetic example is available in [preview.html](preview.html) (download and open locally).

## Українською

Демонстраційний прототип автоматизації документообігу: виявлення однакового вмісту за SHA-256, захист від повторного імпорту та збереження ідентифікаторів подій. Усі дані вигадані.

**Межі демонстрації:** програма працює лише з вбудованими синтетичними прикладами. Інтеграція пошти, архівування реальних документів, контроль строків та резервування потребують окремого налаштування під клієнта. Це не готова система для виробничого використання.

## Scope

This is a technical proof of concept, not a production-ready application. Real email ingestion, document storage, deadlines and backups require separate implementation and validation for each client.
