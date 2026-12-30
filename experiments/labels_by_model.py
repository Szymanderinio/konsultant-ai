"""How many labelled answers of each model are bad (decision 0023). Free: reads only `eval/`.

uv run python -m experiments.labels_by_model
"""

from collections import Counter

from konsultant_ai.evaluation.labels import LABELS, TO_LABEL, load_labels, load_to_label


def main() -> None:
    good = {label.id: label.good for label in load_labels(LABELS)}
    answers = [one for one in load_to_label(TO_LABEL) if one.id in good]
    drawn = Counter(one.model for one in answers)
    bad = Counter(one.model for one in answers if not good[one.id])
    for model in sorted(drawn):
        print(f"{model}: {bad[model]} of {drawn[model]} bad")


if __name__ == "__main__":
    main()
