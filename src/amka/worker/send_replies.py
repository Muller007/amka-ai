"""Explicitly enabled bounded reply sender/poller. Never start automatically."""

import argparse
import json
from collections import Counter

from amka.application.identity import PrivacyPolicy
from amka.infrastructure.database.messaging import PostgresMessaging
from amka.infrastructure.database.outbound import PostgresOutbound, ReplyDispatcher
from amka.infrastructure.database.session import make_sessions
from amka.infrastructure.messaging.twilio import TwilioGateway, TwilioSettings
from amka.infrastructure.messaging.twilio_outbound import (
    TwilioOutbound,
    outbound_enabled,
)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--max-replies", type=int, default=10, choices=range(101))
    parser.add_argument("--max-status-checks", type=int, default=10, choices=range(101))
    args = parser.parse_args()
    if not outbound_enabled():
        raise SystemExit("Outbound disabled. Configure reviewed staging first.")
    settings = TwilioSettings.from_environment()
    policy = PrivacyPolicy.from_environment()
    if settings is None or policy is None or not policy.whatsapp_opt_in_enabled:
        raise SystemExit("Verified messaging and privacy configuration required.")
    gateway = TwilioGateway(settings)
    provider = TwilioOutbound.from_environment(gateway)
    sessions = make_sessions()
    try:
        messaging = PostgresMessaging(sessions, policy, gateway)
        store = PostgresOutbound(sessions, messaging)
        worker = ReplyDispatcher(store, provider)
        expired = store.expire_pending()
        uncertain = store.expire_claims()
        unverified = store.expire_statuses()
        outcomes, statuses = Counter(), Counter()
        for _ in range(args.max_replies):
            result = worker.run_once()
            if result == "idle":
                break
            outcomes[result] += 1
        for _ in range(args.max_status_checks):
            result = store.reconcile_once(provider)
            if result == "idle":
                break
            statuses[result] += 1
        print(
            json.dumps(
                {
                    "job": "send_replies",
                    "outcomes": dict(outcomes),
                    "statuses": dict(statuses),
                    "expired": expired,
                    "interrupted": uncertain,
                    "unverified_delivery": unverified,
                }
            )
        )
    finally:
        sessions.kw["bind"].dispose()
        provider.close()


if __name__ == "__main__":
    main()
