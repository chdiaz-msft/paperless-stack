"""Four bounded synthetic-only image diagnostics; no service configuration changes."""

import argparse
import base64
from datetime import datetime, timezone
import hashlib
import io
import json
import urllib.parse
import urllib.request

from dotenv import dotenv_values
from PIL import Image, ImageDraw, ImageFont

from integration_probe import EVIDENCE, ROOT, request


def patterns():
    red = Image.new("RGB", (512, 512), (255, 255, 255))
    ImageDraw.Draw(red).rectangle((48, 48, 463, 463), fill=(255, 0, 0))
    quadrants = Image.new("RGB", (512, 512))
    draw = ImageDraw.Draw(quadrants)
    for box, color in (
        ((0, 0, 255, 255), (255, 0, 0)),
        ((256, 0, 511, 255), (0, 255, 0)),
        ((0, 256, 255, 511), (0, 0, 255)),
        ((256, 256, 511, 511), (255, 255, 0)),
    ):
        draw.rectangle(box, fill=color)
    digits = Image.new("RGB", (512, 256), "white")
    ImageDraw.Draw(digits).text((65, 70), "7319", fill="black", font=ImageFont.load_default(size=100))
    return [
        ("red-png", red, "PNG", "What color is the large central square? Reply with one color word.", "red"),
        ("quadrants-png", quadrants, "PNG",
         "Name the quadrant colors in top-left, top-right, bottom-left, bottom-right order. "
         "Reply only with four comma-separated color words.", "red,green,blue,yellow"),
        ("digits-png", digits, "PNG", "Transcribe only the four printed digits in this image.", "7319"),
        ("red-jpeg", red, "JPEG", "What color is the large central square? Reply with one color word.", "red"),
    ]


def encode_image(image, image_format):
    buffer = io.BytesIO()
    image.save(buffer, format=image_format)
    encoded = buffer.getvalue()
    with Image.open(io.BytesIO(encoded)) as decoded:
        decoded.load()
        if decoded.size != image.size or decoded.mode != "RGB":
            raise ValueError("encoded image failed local round-trip")
        width, height = decoded.size
        pixels = [
            {"point": list(point), "rgb": list(decoded.getpixel(point))}
            for point in (
                (width // 4, height // 4), (3 * width // 4, height // 4),
                (width // 4, 3 * height // 4), (3 * width // 4, 3 * height // 4),
            )
        ]
    return encoded, pixels


def normalized(answer):
    return "".join(answer.lower().strip().rstrip(".").split())


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    if not EVIDENCE.is_dir():
        raise SystemExit("Create the protected evidence directory first.")
    config = dotenv_values(ROOT / "paperless-gpt" / ".env")
    endpoint = config.get("OPENAI_BASE_URL", "")
    key = config.get("OPENAI_API_KEY")
    parsed = urllib.parse.urlparse(endpoint)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or not key:
        raise SystemExit("Missing or unsafe configured endpoint.")
    proxies = urllib.request.getproxies()
    report = {
        "observed_at": datetime.now(timezone.utc).isoformat(),
        "authorization": "Explicit Phase 1 follow-up authorizes these four generated synthetic patterns only.",
        "endpoint_host": parsed.hostname, "endpoint_path": parsed.path,
        "configured_provider": config.get("VISION_LLM_PROVIDER"),
        "deployment": config.get("VISION_LLM_MODEL"),
        "proxy_schemes": sorted(proxies),
        "proxy_bypass_for_endpoint": urllib.request.proxy_bypass(parsed.hostname),
        "cases": [],
    }
    for name, image, image_format, prompt, expected in patterns():
        encoded, pixels = encode_image(image, image_format)
        extension = "png" if image_format == "PNG" else "jpg"
        (EVIDENCE / f"vision-{name}.{extension}").write_bytes(encoded)
        payload = {
            "model": config.get("VISION_LLM_MODEL"), "temperature": 0, "max_tokens": 100,
            "messages": [{"role": "user", "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {
                    "url": f"data:image/{extension if extension == 'png' else 'jpeg'};base64,"
                           + base64.b64encode(encoded).decode(),
                    "detail": "high",
                }},
            ]}],
        }
        status, raw = request(
            endpoint.rstrip("/") + "/chat/completions",
            {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}, payload)
        case = {
            "case": name, "sha256": hashlib.sha256(encoded).hexdigest(),
            "size": list(image.size), "decoded_sample_pixels": pixels, "format": image_format,
            "request": status, "expected": expected, "matches": False,
        }
        if raw:
            try:
                response = json.loads(raw)
                choice = response.get("choices", [])[0]
                answer = choice.get("message", {}).get("content")
                case.update(
                    response=answer, model=response.get("model"), finish_reason=choice.get("finish_reason"),
                    usage=response.get("usage"),
                    matches=(
                        status.get("http") == 200 and choice.get("finish_reason") == "stop"
                        and isinstance(answer, str) and normalized(answer) == normalized(expected)
                    ),
                )
            except (IndexError, TypeError, ValueError, AttributeError) as exc:
                case["error"] = type(exc).__name__
        report["cases"].append(case)
        (EVIDENCE / "vision-diagnostic.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(f"{name}: HTTP {status.get('http', 'unavailable')}; semantic match={case['matches']}")
    print("Protected evidence: phase1\\.local\\vision-diagnostic.json")
    return int(not all(case["matches"] for case in report["cases"]))


if __name__ == "__main__":
    raise SystemExit(main())
