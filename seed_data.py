import sqlite3
import random
from datetime import datetime, timedelta

DB_PATH = "test_results.db"

PIPELINES = ["frontend-ci", "backend-ci", "e2e-full"]
BRANCHES = ["main", "develop", "feature/auth-rework"]

# (file, test title, fail rate)
TESTS = [
    # Constant failures (>70%)
    ("auth.spec.ts",         "Login > should redirect after OAuth timeout",     0.92),
    ("checkout.spec.ts",     "Checkout > should apply discount code",            0.88),
    ("dashboard.spec.ts",    "Dashboard > should load analytics widget",         0.84),
    ("cart.spec.ts",         "Cart > should update quantity on mobile",           0.78),
    ("notifications.spec.ts","Notifications > should show badge count",          0.74),
    # High flaky (45-70%)
    ("auth.spec.ts",         "Login > should remember session on refresh",       0.68),
    ("search.spec.ts",       "Search > should return results under 2s",          0.63),
    ("checkout.spec.ts",     "Checkout > should complete purchase",              0.58),
    ("profile.spec.ts",      "Profile > should update avatar",                   0.53),
    ("cart.spec.ts",         "Cart > should persist across sessions",            0.48),
    # Medium flaky (30-45%)
    ("auth.spec.ts",         "Login > should login with valid credentials",      0.55),
    ("dashboard.spec.ts",    "Dashboard > should navigate to settings",          0.50),
    ("search.spec.ts",       "Search > should filter by category",               0.45),
    ("checkout.spec.ts",     "Checkout > should show order summary",             0.40),
    ("profile.spec.ts",      "Profile > should save preferences",                0.35),
    # Stable (<15%)
    ("auth.spec.ts",         "Login > should show error on wrong password",      0.15),
    ("dashboard.spec.ts",    "Dashboard > should render header",                 0.10),
    ("search.spec.ts",       "Search > should clear filters",                    0.08),
    ("cart.spec.ts",         "Cart > should add item",                           0.05),
    ("cart.spec.ts",         "Cart > should remove item",                        0.03),
]

ERRORS = [
    "Timeout 30000ms exceeded",
    "Element not found: [data-testid='submit-btn']",
    "net::ERR_CONNECTION_REFUSED",
    "Expected 200 but got 502",
    "Assertion failed: expected true but got false",
    "Page crashed: out of memory",
]

def seed():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()

    c.execute("""
        CREATE TABLE IF NOT EXISTS pipeline_runs (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            pipeline_name TEXT,
            branch        TEXT,
            timestamp     TEXT,
            status        TEXT,
            duration_ms   INTEGER
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS test_results (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            pipeline_run_id INTEGER,
            test_file       TEXT,
            test_title      TEXT,
            status          TEXT,
            duration_ms     INTEGER,
            error_message   TEXT,
            FOREIGN KEY (pipeline_run_id) REFERENCES pipeline_runs(id)
        )
    """)

    c.execute("DELETE FROM test_results")
    c.execute("DELETE FROM pipeline_runs")

    base_date = datetime.now() - timedelta(days=30)
    random.seed(42)

    for i in range(90):
        hours_offset = random.randint(0, 30 * 24)
        timestamp = base_date + timedelta(hours=hours_offset)
        pipeline = random.choices(PIPELINES, weights=[0.4, 0.35, 0.25])[0]
        branch = random.choices(BRANCHES, weights=[0.6, 0.3, 0.1])[0]

        days_elapsed = hours_offset / 24

        if pipeline == "backend-ci":
            # Parte a 100%, crolla al 20% dopo il giorno 15 (regressione introdotta)
            if days_elapsed < 15:
                run_fail_rate = random.uniform(0.00, 0.03)
            else:
                progress = min(1.0, (days_elapsed - 15) / 15)
                run_fail_rate = 0.03 + progress * 0.77  # 3% → 80%
            test_statuses = [
                "failed" if random.random() < run_fail_rate else "passed"
                for _ in TESTS
            ]

        elif pipeline == "e2e-full":
            # Oscilla: alcune run vanno sopra l'80%, altre sotto
            if random.random() < 0.45:
                run_fail_rate = random.uniform(0.04, 0.18)   # buona: >82% pass
            else:
                run_fail_rate = random.uniform(0.22, 0.42)   # cattiva: 58-78% pass
            test_statuses = [
                "failed" if random.random() < run_fail_rate else "passed"
                for _ in TESTS
            ]

        else:
            # frontend-ci: usa i fail rate base per test
            test_statuses = [
                "failed" if random.random() < fail_rate else "passed"
                for _, _, fail_rate in TESTS
            ]

        pipeline_status = "failed" if "failed" in test_statuses else "passed"
        pipeline_duration = random.randint(25000, 130000)

        c.execute(
            "INSERT INTO pipeline_runs (pipeline_name, branch, timestamp, status, duration_ms) VALUES (?, ?, ?, ?, ?)",
            (pipeline, branch, timestamp.isoformat(), pipeline_status, pipeline_duration),
        )
        run_id = c.lastrowid

        for j, (file, title, _) in enumerate(TESTS):
            status = test_statuses[j]
            duration = random.randint(150, 8000)
            error = random.choice(ERRORS) if status == "failed" else None
            c.execute(
                "INSERT INTO test_results (pipeline_run_id, test_file, test_title, status, duration_ms, error_message) VALUES (?, ?, ?, ?, ?, ?)",
                (run_id, file, title, status, duration, error),
            )

    conn.commit()
    conn.close()
    print(f"Database '{DB_PATH}' creato con 90 run e {90 * len(TESTS)} risultati.")

if __name__ == "__main__":
    seed()
