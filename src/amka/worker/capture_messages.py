"""Trusted bounded worker invocation; not automatically deployed or scheduled."""

import argparse
import json
import os
from collections import Counter

from amka.application.identity import PrivacyPolicy
from amka.infrastructure.database.capture import CaptureProcessor, PostgresCapture
from amka.infrastructure.database.messaging import PostgresMessaging
from amka.infrastructure.database.session import make_sessions
from amka.infrastructure.extraction.openai import OpenAIExtractor
from amka.infrastructure.messaging.twilio import TwilioGateway, TwilioSettings


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--max-messages", type=int, default=10, choices=range(1, 101))
    args = parser.parse_args()
    if os.getenv("AMKA_ENABLE_CAPTURE_WORKER", "false") != "true":
        raise SystemExit("Capture worker disabled. Configure reviewed staging first.")
    settings = TwilioSettings.from_environment()
    policy = PrivacyPolicy.from_environment()
    if settings is None or policy is None or not policy.whatsapp_opt_in_enabled:
        raise SystemExit("Verified messaging and privacy configuration required.")
    external = OpenAIExtractor.from_environment()
    sessions = make_sessions()
    try:
        messaging = PostgresMessaging(sessions, policy, TwilioGateway(settings))
        processor = CaptureProcessor(
            messaging, PostgresCapture(sessions, messaging), external
        )
        counts = Counter()
        for _ in range(args.max_messages):
            outcome = processor.run_once()
            if outcome == "idle":
                break
            counts[outcome] += 1
        print(json.dumps({"job": "capture_messages", "outcomes": dict(counts)}))
    finally:
        sessions.kw["bind"].dispose()
        if external is not None:
            external.client.close()


if __name__ == "__main__":
    main()
