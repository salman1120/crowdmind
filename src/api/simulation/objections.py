"""Cluster a panel's distinct objection labels by cosine distance."""

from collections.abc import Callable
from itertools import combinations
from math import isfinite, sqrt

from src.api.schemas.product import Objection


def group_objections(
    objections: list[Objection], embed: Callable[[list[str]], list[list[float]]],
) -> list[list[Objection]]:
    """Cluster objections using the supplied embeddings and similarity threshold."""
    if not objections:
        return []
    vectors = embed([row.label for row in objections])
    if len(vectors) != len(objections) or not vectors[0] or any(len(v) != len(vectors[0]) for v in vectors):
        raise ValueError("Invalid objection embeddings")
    norms = [sqrt(sum(value * value for value in v)) for v in vectors]
    if any(norm == 0 or not isfinite(norm) for norm in norms):
        raise ValueError("Invalid objection embeddings")
    if len(objections) == 1:
        return [objections]
    unit = [[value / norm for value in vector] for vector, norm in zip(vectors, norms, strict=True)]
    distances = [[max(0.0, 1 - sum(a * b for a, b in zip(left, right, strict=True)))
                  for right in unit] for left in unit]

    def linkage(left: list[int], right: list[int]) -> float:
        return sum(distances[i][j] for i in left for j in right) / (len(left) * len(right))

    def silhouette(partition: list[list[int]]) -> float:
        score = 0.0
        for group in partition:
            if len(group) == 1:
                continue
            for i in group:
                cohesion = sum(distances[i][j] for j in group if j != i) / (len(group) - 1)
                separation = min(linkage([i], other) for other in partition if other is not group)
                scale = max(cohesion, separation)
                if scale:
                    score += (separation - cohesion) / scale
        return score / len(objections)

    clusters = [[i] for i in range(len(objections))]
    if len(clusters) == 2:
        best = [[0, 1]] if distances[0][1] <= 0.35 else clusters
    else:
        best = clusters
        best_score = 0.0
        while len(clusters) > 2:
            i, j = min(combinations(range(len(clusters)), 2), key=lambda pair: linkage(
                clusters[pair[0]], clusters[pair[1]],
            ))
            clusters = [group if k != i else group + clusters[j] for k, group in enumerate(clusters) if k != j]
            if len(clusters) <= 5:
                score = silhouette(clusters)
                if len(best) > 5 or score > best_score:
                    best, best_score = clusters, score
        if max(distances[i][j] for i, j in combinations(range(len(objections)), 2)) <= 0.35:
            best = [list(range(len(objections)))]
    return [[objections[i] for i in group] for group in best]


def summarize_groups(groups: list[list[Objection]], names: list[str]) -> list[Objection]:
    """Return counted objection clusters with their selected names."""
    result = []
    for group, name in zip(groups, names, strict=True):
        ids = sorted({persona_id for objection in group for persona_id in objection.persona_ids})
        result.append(Objection(label=name, count=len(ids), persona_ids=ids))
    return sorted(result, key=lambda row: (-row.count, row.label.casefold()))
