"""Run periodically in the trusted worker environment; no Twilio or payload key needed."""

import json

from amka.infrastructure.database.messaging import PostgresMessaging
from amka.infrastructure.database.session import make_sessions


def main():
    sessions = make_sessions()
    try:
        count = PostgresMessaging(sessions, None).purge_expired(limit=1000)
        print(json.dumps({"job": "purge_expired_messaging_payloads", "purged": count}))
    finally:
        sessions.kw["bind"].dispose()


if __name__ == "__main__":
    main()
