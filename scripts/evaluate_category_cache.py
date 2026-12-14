"""Measure safe category-reuse scores on synthetic labeled pairs."""

import os
from math import dist

from dotenv import load_dotenv

from src.api.research.research_providers import cloudflare_model_url, embed_texts

PAIRS = (
    (True, "office lunch delivery", "office lunch box delivery"),
    (True, "tiffin subscription", "tiffin meal subscription"),
    (True, "online coding courses", "online programming courses"),
    (True, "personal budget planner app", "personal budgeting app"),
    (True, "dog grooming service", "pet grooming for dogs"),
    (True, "electric scooter rentals", "electric scooter rental service"),
    (True, "home solar installation", "residential solar panel installation"),
    (True, "online maths tutoring", "online math tutoring"),
    (True, "bookkeeping software", "bookkeeping software tools"),
    (True, "renewable energy installer", "renewable energy installation"),
    (False, "office lunch delivery", "office catering services"),
    (False, "tiffin meal subscription", "meal kit subscription"),
    (False, "online coding courses", "online coding interview preparation"),
    (False, "personal budgeting app", "small business budgeting app"),
    (False, "dog grooming service", "cat grooming service"),
    (False, "electric scooter rentals", "electric scooter sales"),
    (False, "home solar installation", "home solar panel cleaning"),
    (False, "online maths tutoring", "online physics tutoring"),
    (False, "bookkeeping software", "payroll software"),
    (False, "renewable energy installer", "renewable energy investing"),
    (False, "home gym equipment", "gym membership"),
    (False, "budget mobile phones", "mobile phone insurance"),
)


def main() -> None:
    load_dotenv("src/api/.env", override=False)
    phrases = list(dict.fromkeys(text for _, first, second in PAIRS for text in (first, second)))
    vectors = embed_texts(cloudflare_model_url(os.environ["CLOUDFLARE_ACCOUNT_ID"]),
                          os.environ["CLOUDFLARE_API_TOKEN"], phrases)
    unit = {text: [value / dist(vector, [0] * len(vector)) for value in vector]
            for text, vector in zip(phrases, vectors, strict=True)}
    scores = []
    for positive, first, second in PAIRS:
        score = sum(a * b for a, b in zip(unit[first], unit[second], strict=True))
        scores.append((positive, score))
        print(f"{'reuse' if positive else 'keep separate':13} {score:.4f}  {first} / {second}")
    for threshold in (0.85, 0.90, 0.92, 0.94, 0.96, 0.98):
        tp = sum(label and score > threshold for label, score in scores)
        fp = sum(not label and score > threshold for label, score in scores)
        print(f"threshold > {threshold:.2f}: true positives={tp}, false positives={fp}")


if __name__ == "__main__":
    main()
