"""Create three fictional OCR practice cards in a new Studio dataset."""

import argparse
import io

import httpx
from PIL import Image, ImageDraw, ImageFont


def card(title, code, route, color, number):
    image = Image.new("RGB", (1100, 760), "#fffdf5")
    draw = ImageDraw.Draw(image)
    ink = "#182c36"

    def text(x, y, value, size, bold=False, fill=ink):
        try:
            font = ImageFont.truetype(
                "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf", size
            )
        except OSError:
            font = ImageFont.load_default(size=size)
        draw.text((x, y), value, font=font, fill=fill, anchor="lt")

    draw.rectangle((0, 0, 1100, 18), fill=color)
    draw.rounded_rectangle((60, 67, 143, 150), 12, fill=color)
    for i in range(3):
        draw.line((76 + i * 18, 126, 94 + i * 18, 90), fill="white", width=8)
    text(164, 88, "Atlas Supply", 48, True)
    text(729, 95, "Dispatch record", 34)
    draw.line((60, 196, 1040, 196), fill=ink, width=3)
    text(60, 244, "Destination", 30)
    text(58, 304, title, 84, True)
    text(60, 428, route, 39)
    draw.rectangle((775, 246, 1036, 487), outline=color, width=5)
    text(819, 284, "ZONE", 45, True, color)
    text(825, 361, number, 110, True, color)
    draw.line((60, 546, 1040, 546), fill=ink, width=3)
    text(60, 593, "Tracking number", 27)
    text(60, 645, code, 48, True)
    x = 627
    for i in range(51):
        width = 2 + (i * i + int(number)) % 7
        draw.rectangle((x, 592, x + width, 687), fill=ink)
        x += width + 3
    out = io.BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()


def seed(client):
    def post(path, **kwargs):
        return (
            client.post(path, headers={"X-Studio": "1"}, **kwargs)
            .raise_for_status()
            .json()
        )

    dataset = post(
        "/api/datasets",
        json={
            "name": "Dispatch labels",
            "classes": ["Destination", "Tracking ID", "Zone", "Barcode"],
        },
    )
    for args in [
        ("Portland", "AT 2308 416", "Northwest depot", "#205db4", "04"),
        ("Denver", "AT 8175 329", "Mountain depot", "#19746b", "02"),
        ("Brooklyn", "AT 6519 702", "Atlantic depot", "#ad4927", "09"),
    ]:
        post(
            f"/api/datasets/{dataset['id']}/images",
            files={"file": (args[0].lower() + ".png", card(*args), "image/png")},
        )
    return dataset


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8176)
    args = parser.parse_args()
    with httpx.Client(
        base_url=f"http://127.0.0.1:{args.port}", trust_env=False
    ) as client:
        print(seed(client))
