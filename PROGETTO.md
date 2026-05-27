# Pipeline Failure Dashboard — Documentazione

## Cosa mostra la dashboard (demo)

La dashboard visualizza i risultati delle pipeline di test Playwright nel tempo, con l'obiettivo di identificare rapidamente i test più problematici e monitorare la salute generale delle pipeline.

**KPI in cima alla pagina:**
- Numero totale di run eseguite nel periodo
- Pass rate medio (% di test passati)
- Numero totale di test falliti
- Numero di "constant failures" (test che superano la soglia di fallimento configurata)

**Grafici:**
- **Andamento Pass Rate** — linea temporale per pipeline; mostra l'evoluzione della qualità nel tempo. Evidenzia regressioni (es. crollo improvviso) e instabilità (es. oscillazione).
- **Top 10 Test più Falliti** — bar chart orizzontale con i test che hanno accumulato più fallimenti assoluti.
- **Constant Failures** — test che superano una soglia percentuale di fallimento configurabile dal sidebar (default 60%). Sono i candidati prioritari da correggere.
- **Distribuzione Errori** — donut chart con i messaggi di errore più frequenti (timeout, element not found, ecc.).
- **Durata Media per File** — bar chart che mostra quali file di test sono mediamente più lenti.

**Filtri sidebar:**
- Pipeline (frontend-ci, backend-ci, e2e-full, o tutte)
- Branch (main, develop, ecc.)
- Soglia % per la definizione di "constant failure"

---

## Architettura completa (produzione)

```
Jenkins Pipeline
      │
      ▼
Playwright (Node.js)
  --reporter=json → results.json
      │
      ▼
ingest.py (post-build step)
  legge results.json + variabili Jenkins
  scrive documento su MongoDB
      │
      ▼
MongoDB Atlas (o self-hosted)
  collection: pipeline_runs
      │
      ▼
Streamlit Dashboard
  legge da MongoDB con pymongo
  mostra grafici interattivi
```

---

## 1. Playwright — configurazione reporter JSON

Nel file `playwright.config.ts` aggiungere il reporter JSON:

```typescript
import { defineConfig } from '@playwright/test';

export default defineConfig({
  reporter: [
    ['list'],                                          // output console
    ['json', { outputFile: 'results/results.json' }]  // file per l'ingestione
  ],
});
```

Il file JSON prodotto da Playwright ha questa struttura:

```json
{
  "stats": {
    "startTime": "2024-05-27T10:00:00.000Z",
    "duration": 45230,
    "expected": 95,
    "unexpected": 5,
    "skipped": 0
  },
  "suites": [
    {
      "title": "auth.spec.ts",
      "file": "auth.spec.ts",
      "specs": [
        {
          "title": "Login > should redirect after OAuth timeout",
          "tests": [
            {
              "results": [
                {
                  "status": "failed",
                  "duration": 30012,
                  "error": { "message": "Timeout 30000ms exceeded" }
                }
              ]
            }
          ]
        }
      ]
    }
  ]
}
```

---

## 2. Jenkins — Jenkinsfile

Jenkins espone variabili d'ambiente automatiche (`JOB_NAME`, `BUILD_NUMBER`, `GIT_BRANCH`) che lo script di ingestione usa per taggare ogni run.

```groovy
pipeline {
    agent any

    environment {
        MONGODB_URI = credentials('mongodb-uri')  // credenziale salvata in Jenkins
    }

    stages {
        stage('Install') {
            steps {
                sh 'npm ci'
            }
        }

        stage('Test') {
            steps {
                sh 'npx playwright test'
            }
        }
    }

    post {
        always {
            // Eseguito sempre, anche se i test falliscono
            sh 'pip3 install pymongo'
            sh 'python3 ingest.py results/results.json'
        }
    }
}
```

---

## 3. Script di ingestione (ingest.py)

Questo script va nella root del progetto e viene chiamato da Jenkins come post-build step.
Legge il JSON di Playwright, lo arricchisce con i metadati Jenkins e lo scrive su MongoDB.

```python
import json
import os
import sys
from datetime import datetime, timezone
from pymongo import MongoClient


def parse_suite(suite, results):
    """Ricorsivo: estrae tutti i test da suite annidate."""
    for spec in suite.get("specs", []):
        for test in spec.get("tests", []):
            result = test["results"][0] if test["results"] else {}
            error = result.get("error")
            results.append({
                "title": f"{suite['title']} > {spec['title']}",
                "file": suite.get("file", suite["title"]),
                "status": result.get("status", "unknown"),
                "duration_ms": result.get("duration", 0),
                "error_message": error.get("message") if error else None,
            })
    for child in suite.get("suites", []):
        parse_suite(child, results)


def ingest(json_path):
    with open(json_path, encoding="utf-8") as f:
        report = json.load(f)

    tests = []
    for suite in report.get("suites", []):
        parse_suite(suite, tests)

    overall_status = "failed" if any(t["status"] == "failed" for t in tests) else "passed"

    doc = {
        "pipeline_name": os.environ.get("JOB_NAME", "unknown"),
        "branch": os.environ.get("GIT_BRANCH", "unknown").replace("origin/", ""),
        "build_number": int(os.environ.get("BUILD_NUMBER", 0)),
        "timestamp": datetime.now(timezone.utc),
        "duration_ms": report.get("stats", {}).get("duration", 0),
        "status": overall_status,
        "tests": tests,
    }

    client = MongoClient(os.environ["MONGODB_URI"])
    db = client["playwright_dashboard"]
    db["pipeline_runs"].insert_one(doc)

    print(f"Ingested: {len(tests)} tests | status: {overall_status}")


if __name__ == "__main__":
    ingest(sys.argv[1])
```

---

## 4. MongoDB — schema documento

Ogni pipeline run è un singolo documento nella collection `pipeline_runs`:

```json
{
  "_id": "ObjectId generato da MongoDB",
  "pipeline_name": "frontend-ci",
  "branch": "main",
  "build_number": 142,
  "timestamp": "2024-05-27T10:00:00Z",
  "duration_ms": 45230,
  "status": "failed",
  "tests": [
    {
      "title": "Login > should redirect after OAuth timeout",
      "file": "auth.spec.ts",
      "status": "failed",
      "duration_ms": 30012,
      "error_message": "Timeout 30000ms exceeded"
    },
    {
      "title": "Login > should login with valid credentials",
      "file": "auth.spec.ts",
      "status": "passed",
      "duration_ms": 812,
      "error_message": null
    }
  ]
}
```

**Indici consigliati** (da creare una volta su MongoDB Atlas o shell):

```javascript
db.pipeline_runs.createIndex({ timestamp: -1 })
db.pipeline_runs.createIndex({ pipeline_name: 1, timestamp: -1 })
db.pipeline_runs.createIndex({ "tests.title": 1 })
```

---

## 5. Streamlit — connessione a MongoDB (produzione)

Sostituire il blocco `load_data()` della demo (che usa SQLite) con questo:

```python
from pymongo import MongoClient
import pandas as pd
import os
import streamlit as st

@st.cache_resource
def get_db():
    client = MongoClient(os.environ["MONGODB_URI"])
    return client["playwright_dashboard"]

@st.cache_data(ttl=60)
def load_data():
    db = get_db()

    # Pipeline runs (senza i test, per i KPI e il trend)
    runs_raw = list(db.pipeline_runs.find({}, {"tests": 0}))
    runs = pd.DataFrame(runs_raw)
    runs["timestamp"] = pd.to_datetime(runs["timestamp"])

    # Test risultati (flatten con aggregation pipeline)
    pipeline = db.pipeline_runs.aggregate([
        {"$unwind": "$tests"},
        {"$project": {
            "pipeline_name": 1,
            "branch": 1,
            "timestamp": 1,
            "test_title": "$tests.title",
            "test_file": "$tests.file",
            "status": "$tests.status",
            "duration_ms": "$tests.duration_ms",
            "error_message": "$tests.error_message",
        }}
    ])
    tests = pd.DataFrame(list(pipeline))
    tests["timestamp"] = pd.to_datetime(tests["timestamp"])

    return runs, tests
```

La variabile d'ambiente `MONGODB_URI` va impostata su Streamlit Community Cloud nella sezione **Secrets** (formato TOML):

```toml
MONGODB_URI = "mongodb+srv://user:password@cluster.mongodb.net/"
```

---

## Stack tecnologico completo

| Componente | Tecnologia | Note |
|---|---|---|
| Test runner | Playwright (Node.js) | Reporter JSON abilitato |
| CI/CD | Jenkins | Post-build step chiama ingest.py |
| Database | MongoDB Atlas | Free tier sufficiente per demo |
| Ingestione | Python + pymongo | Script standalone, nessuna dipendenza esterna |
| Dashboard | Python + Streamlit | Deploy su Streamlit Community Cloud |

## Dipendenze Python (requirements.txt completo per produzione)

```
streamlit
pandas
plotly
pymongo[srv]
```
