"""Test Foundry Chat Completions using settings from paperless-ai/.env."""

from pathlib import Path
import sys

try:
    from dotenv import dotenv_values
    from openai import OpenAI
except ImportError:
    sys.exit("Install dependencies first: python -m pip install openai python-dotenv")


def main():
    env_path = Path(__file__).resolve().parent / "paperless-ai" / ".env"
    settings = dotenv_values(env_path)
    endpoint = settings.get("CUSTOM_BASE_URL")
    deployment_name = settings.get("CUSTOM_MODEL")
    api_key = settings.get("CUSTOM_API_KEY")

    if not endpoint or not deployment_name:
        sys.exit(f"Set CUSTOM_BASE_URL and CUSTOM_MODEL in {env_path}")
    if not api_key or api_key.startswith("REPLACE_") or api_key == "<your-api-key>":
        sys.exit(f"Set CUSTOM_API_KEY to your Foundry resource API key in {env_path}")

    print(f"Testing {deployment_name} at {endpoint}")
    try:
        with OpenAI(base_url=endpoint, api_key=api_key, timeout=60, max_retries=0) as client:
            completion = client.chat.completions.create(
                model=deployment_name,
                messages=[
                    {"role": "user", "content": "What is the capital of France?"}
                ],
            )
    except Exception as exc:
        # Avoid printing request details or credentials.
        status = getattr(exc, "status_code", None)
        detail = f" (HTTP {status})" if status else ""
        print(f"Request failed: {type(exc).__name__}{detail}", file=sys.stderr)
        if status in (401, 403):
            print("Check your API key and whether API key access is enabled.", file=sys.stderr)
        elif status == 404:
            print("Check your endpoint and deployment name.", file=sys.stderr)
        elif status == 429:
            print("Check deployment quota or retry later.", file=sys.stderr)
        return 1

    if not completion.choices or not completion.choices[0].message.content:
        print("Request completed but returned no text.", file=sys.stderr)
        return 1
    print("Success! Response:")
    print(completion.choices[0].message.content)
    return 0


if __name__ == "__main__":
    sys.exit(main())
