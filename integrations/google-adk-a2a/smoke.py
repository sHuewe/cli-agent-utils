"""Exercise the real ADK RemoteA2aAgent without a local orchestrator LLM."""
import argparse
import asyncio
import uuid

from google.adk.runners import InMemoryRunner
from google.genai import types

from a2a_remote import make_client, make_remote


async def run(prompt: str, expected: str | None) -> None:
    client, card_url = make_client()
    async with client:
        remote = make_remote(client, card_url)
        runner = InMemoryRunner(agent=remote, app_name="a2a_smoke")
        user = "smoke"
        session = await runner.session_service.create_session(
            app_name="a2a_smoke", user_id=user, session_id=uuid.uuid4().hex
        )
        replies = []
        async for event in runner.run_async(
            user_id=user,
            session_id=session.id,
            new_message=types.Content(
                role="user", parts=[types.Part(text=prompt)]
            ),
        ):
            if event.error_code or event.error_message:
                raise RuntimeError(
                    f"ADK remote error: {event.error_code} {event.error_message}"
                )
            if event.author == remote.name and event.content and not event.partial:
                replies.extend(
                    p.text for p in (event.content.parts or []) if p.text
                )
        answer = "\n".join(replies).strip()
        if not answer:
            raise RuntimeError("No textual response from the remote agent.")
        print(answer)
        if expected is not None and expected.casefold() not in answer.casefold():
            raise SystemExit("FAIL: expected text missing in remote response.")
        print("PASS: ADK received a textual A2A response.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prompt")
    parser.add_argument("--expect", help="Case-insensitive expected substring.")
    args = parser.parse_args()
    asyncio.run(run(args.prompt, args.expect))
