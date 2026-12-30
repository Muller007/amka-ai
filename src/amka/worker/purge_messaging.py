"""Run periodically in the trusted worker environment; no Twilio or payload key needed."""

import json

from amka.infrastructure.database.capture import PostgresCapture
from amka.infrastructure.database.messaging import PostgresMessaging
from amka.infrastructure.database.outbound import PostgresOutbound
from amka.infrastructure.database.session import make_sessions


def main():
    sessions = make_sessions()
    try:
        count = PostgresMessaging(sessions, None).purge_expired(limit=1000)
        drafts = PostgresCapture(sessions, None).purge_expired()
        replies = PostgresOutbound(sessions, None)
        expired_replies = replies.expire_pending()
        interrupted_replies = replies.expire_claims()
        unverified_delivery = replies.expire_statuses()
        print(
            json.dumps(
                {
                    "job": "purge_expired_messaging_payloads",
                    "purged": count,
                    "expired_drafts": drafts,
                    "expired_replies": expired_replies,
                    "interrupted_replies": interrupted_replies,
                    "unverified_delivery": unverified_delivery,
                }
            )
        )
    finally:
        sessions.kw["bind"].dispose()


if __name__ == "__main__":
    main()
