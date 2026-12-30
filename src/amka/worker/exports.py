"""Run in the trusted private worker environment; disabled by default."""

import argparse
import json
from collections import Counter

from amka.application.identity import PrivacyPolicy
from amka.infrastructure.database.exports import ExportSettings, PostgresExports
from amka.infrastructure.database.session import make_sessions


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--max-jobs", type=int, choices=range(101), default=10)
    parser.add_argument("--purge-only", action="store_true")
    args = parser.parse_args()
    settings = None if args.purge_only else ExportSettings.from_environment()
    policy = None if args.purge_only else PrivacyPolicy.from_environment()
    if not args.purge_only and (settings is None or policy is None):
        raise SystemExit(
            "Exports disabled. Configure the reviewed privacy notice and key first."
        )
    sessions = make_sessions()
    try:
        store = PostgresExports(sessions, policy, settings)
        purged = store.purge()
        outcomes = Counter()
        if not args.purge_only:
            for _ in range(args.max_jobs):
                result = store.run_once()
                if result == "idle":
                    break
                outcomes[result] += 1
        print(
            json.dumps(
                {
                    "job": "report_exports",
                    "maintenance": purged,
                    "outcomes": dict(outcomes),
                }
            )
        )
    finally:
        sessions.kw["bind"].dispose()


if __name__ == "__main__":
    main()
