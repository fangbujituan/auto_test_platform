"""Reproducible, single-process SQLite HTTP-handler benchmark; never uses the app DB."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import platform
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from sqlalchemy import insert

from app.models.base import db
from app.models.requirement import Requirement
from app.tests.test_requirement_workbench import app as app_fixture


def benchmark():
    with TemporaryDirectory(prefix="atp-requirement-benchmark-") as folder:
        fixture = app_fixture.__wrapped__(Path(folder))
        app = next(fixture)
        try:
            with app.app_context():
                db.session.execute(insert(Requirement), [{
                    "id": 10000 + index, "project_id": 1, "creator_id": 1,
                    "title": f"Benchmark sample {index}", "req_number": f"ATP{10000 + index:06}",
                    "description": "<p>Searchable benchmark description</p>",
                    "description_text": "Searchable benchmark description", "revision": 1,
                    "status": "testing" if index % 2 else "in_progress", "priority": "medium",
                    "assignee_ids": [1, 2] if index % 2 else [], "sprint_id": 1,
                    "created_at": datetime(2026, 11, 1), "updated_at": datetime(2026, 11, 2),
                } for index in range(1, 10001)])
                db.session.commit()
            client = app.test_client(use_cookies=False)
            urls = {
                "list_100_rows": "/api/requirements?project_id=1&per_page=100",
                "filtered_list_100_rows": "/api/requirements?project_id=1&per_page=100&statuses=testing,in_progress&assignee_ids=1&keyword=sample",
                "detail": "/api/requirements/10001",
                "overview": "/api/requirements/overview?project_id=1",
            }
            measurements = {}
            for name, url in urls.items():
                samples = []
                for index in range(35):
                    start = perf_counter()
                    response = client.get(url, headers=app.config["TEST_HEADERS"])
                    elapsed = (perf_counter() - start) * 1000
                    if response.status_code != 200:
                        raise RuntimeError(f"{name} returned {response.status_code}")
                    if index >= 5:
                        samples.append(elapsed)
                ordered = sorted(samples)
                measurements[name] = {
                    "samples": len(samples), "p50_ms": round(median(samples), 2),
                    "p95_ms": round(ordered[28], 2), "max_ms": round(max(samples), 2),
                }
            return {
                "database": "temporary SQLite", "project_requirement_count": 10006,
                "python": platform.python_version(), "platform": platform.system(),
                "execution": "single process Flask test client; no network; concurrency 1",
                "warmup_requests_per_endpoint": 5, "measurements": measurements,
                "limitations": "Local regression signal only; not a production or MySQL performance guarantee.",
            }
        finally:
            fixture.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = json.dumps(benchmark(), indent=2, ensure_ascii=False)
    if args.output:
        args.output.write_text(result + "\n", encoding="utf-8")
    print(result)


if __name__ == "__main__":
    main()
