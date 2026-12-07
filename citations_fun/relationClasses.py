"""Which links are citations: every source's relation, seen from the dataset's side, and its class.

The merge used to count every link as a citation. Most Scholexplorer links
are not: ``HasAmongTopNSimilarDocuments`` is a similarity recommendation
(5,941 of the 14,500 rows of Results/v3 in November 2026), and others say one
dataset is a version or part of another, or that the dataset was derived
from the other work. Only citations and supplements are counted now, by any
work, another NERC dataset included, as DataCite's citationCount counts them;
the rest go to filtered_out_df.csv.

Relations are named in the DataCite vocabulary from the dataset's side:
"IsCitedBy" means the other work cites the dataset. Each source states them
differently:

- DataCite rows are already from the dataset's side (``is-referenced-by``).
- Scholexplorer states "source *relation* target" with the dataset as the
  target (``IsRelatedTo/cites``: the source cites the dataset), so the
  relation is turned round.
- Overton's policy documents reference the dataset.
"""

import re

import pandas as pd

# DataCite relationType pairs: each relation and its inverse.
_PAIRS = [
    ("IsCitedBy", "Cites"),
    ("IsSupplementTo", "IsSupplementedBy"),
    ("IsContinuedBy", "Continues"),
    ("IsDescribedBy", "Describes"),
    ("HasMetadata", "IsMetadataFor"),
    ("HasVersion", "IsVersionOf"),
    ("IsNewVersionOf", "IsPreviousVersionOf"),
    ("IsPartOf", "HasPart"),
    ("IsReferencedBy", "References"),
    ("IsDocumentedBy", "Documents"),
    ("IsCompiledBy", "Compiles"),
    ("IsVariantFormOf", "IsOriginalFormOf"),
    ("IsIdenticalTo", "IsIdenticalTo"),
    ("IsReviewedBy", "Reviews"),
    ("IsDerivedFrom", "IsSourceOf"),
    ("IsRequiredBy", "Requires"),
    ("IsObsoletedBy", "Obsoletes"),
    ("IsCollectedBy", "Collects"),
    ("IsTranslationOf", "HasTranslation"),
    ("IsPublishedIn", "IsPublishedIn"),
]
SIMILARITY = "HasAmongTopNSimilarDocuments"

INVERSE = {SIMILARITY: SIMILARITY}
for _a, _b in _PAIRS:
    INVERSE[_a], INVERSE[_b] = _b, _a
VOCABULARY = {name.lower(): name for name in INVERSE}

# Class of each relation from the dataset's side. A relation not listed is
# outgoing (the dataset cites, or is derived from, the other work).
CLASS_OF = {
    "IsCitedBy": "citation",
    "IsReferencedBy": "citation",
    # Supplements count in either direction: data centres write "dataset
    # IsSupplementTo article", DataCite counts "article is-supplement-to dataset".
    "IsSupplementTo": "supplement",
    "IsSupplementedBy": "supplement",
    "IsDocumentedBy": "documentation",
    "IsDescribedBy": "documentation",
    "IsReviewedBy": "documentation",
    "IsRequiredBy": "other",
    "IsSourceOf": "other",
    "Compiles": "other",
    "IsPartOf": "version-or-part",
    "HasPart": "version-or-part",
    "IsNewVersionOf": "version-or-part",
    "IsPreviousVersionOf": "version-or-part",
    "HasVersion": "version-or-part",
    "IsVersionOf": "version-or-part",
    "Continues": "version-or-part",
    "IsContinuedBy": "version-or-part",
    "IsVariantFormOf": "version-or-part",
    "IsOriginalFormOf": "version-or-part",
    "Obsoletes": "version-or-part",
    "IsObsoletedBy": "version-or-part",
    "IsIdenticalTo": "version-or-part",
    SIMILARITY: "similarity",
}
COUNTED_CLASSES = {"citation", "supplement"}
# Classes that say the other work used the dataset. When that work is itself a
# NERC dataset, the link is labelled a dataset-link; a citation or supplement
# between two NERC datasets is still counted, as DataCite counts it.
USE_CLASSES = {"citation", "supplement", "documentation", "other"}
NERC_PREFIX = "10.5285/"


def canonical(relation):
    """A relation's name in the DataCite vocabulary, however it is spelled.

    Args:
        relation: For example ``"is-referenced-by"``, ``"cites"`` or
            ``"HasAmongTopNSimilarDocuments"``.

    Returns:
        The CamelCase name, or None when it is empty or unknown.
    """
    if not isinstance(relation, str) or not relation.strip():
        return None
    return VOCABULARY.get(re.sub(r"[^a-z]", "", relation.lower()))


def dataset_relation(relation_type, source_id):
    """A link's relation from the dataset's side.

    Args:
        relation_type: The relation as the source gave it.
        source_id: The row's source: ``scholex``, ``overton`` or a DataCite one.

    Returns:
        The relation in the DataCite vocabulary, or None when it is unknown.
    """
    if source_id == "overton":
        return "IsReferencedBy"
    if source_id == "scholex":
        # "Name/SubType", stated with the dataset as the target: turn it round.
        name, _, subtype = str(relation_type).partition("/")
        stated = canonical(subtype) or canonical(name)
        return INVERSE.get(stated) if stated else None
    return canonical(relation_type)


def relation_class(relation_type, source_id, pub_doi):
    """The class of one link.

    Args:
        relation_type: The relation as the source gave it.
        source_id: The row's source.
        pub_doi: The citing work's identifier.

    Returns:
        ``citation``, ``supplement``, ``documentation``, ``other``,
        ``dataset-link`` (a use of the dataset by another NERC dataset),
        ``version-or-part`` or ``similarity``; or None when the relation is
        outgoing or unknown.
    """
    klass = CLASS_OF.get(dataset_relation(relation_type, source_id))
    if klass in USE_CLASSES and str(pub_doi).lower().startswith(NERC_PREFIX):
        return "dataset-link"
    return klass


def is_counted(df):
    """Which rows are citations: citations and supplements of the dataset.

    A NERC dataset that cites or supplements another counts like any other
    work, as it does in DataCite's citationCount (links between NERC datasets
    used to be left out). The relation decides, not who the citing work is.

    Args:
        df: Merged citations with ``relation_type`` and ``source_id`` columns.

    Returns:
        A boolean Series, True for a citation or supplement of the dataset.
    """
    classes = [CLASS_OF.get(dataset_relation(r, s)) for r, s in zip(df["relation_type"], df["source_id"])]
    return pd.Series([c in COUNTED_CLASSES for c in classes], index=df.index)
