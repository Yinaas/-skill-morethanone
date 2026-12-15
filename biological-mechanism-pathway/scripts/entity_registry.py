#!/usr/bin/env python3
"""Deterministic V3 entity identity normalization and resolution.

The resolver deliberately handles *identity only*.  It never imports biological
relations and never merges input entities, even when their names or identifiers
are equal.

Offline cache format (JSON)::

    {"records": [
      {
        "source": "HGNC",              # "database" is also accepted
        "query": "TP53",
        "species": "human",            # object form is accepted; null is explicit
        "canonical_name": "TP53",
        "database_id": "HGNC:11998",
        "database_version": null,
        "url": "https://...",
        "query_date": "2026-01-01",
        "raw_response": {"...": "..."},
        "response_sha256": "..."       # optional integrity check
      }
    ]}

A cache record is matched by source/database, case-insensitive query, and
species.  Queries may match the canonical name, original label, or an alias.
When ``raw_response`` is a string its UTF-8 bytes are hashed; JSON values are
hashed as compact, sorted-key UTF-8 JSON.  A supplied hash that cannot be
checked, or does not match, is an error rather than a verification success.

Network access is opt-in.  Implemented public, documented GET endpoints are:

* NCBI Gene: https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi
* UniProt:   https://rest.uniprot.org/uniprotkb/search
* Ensembl:   https://rest.ensembl.org/xrefs/symbol/{species}/{symbol}
* HGNC:      https://rest.genenames.org/search/symbol/{symbol}

GO, Reactome, KEGG, ChEBI, and MGI are manual/pending sources for network
resolution, but fully supported through explicit offline cache records.
"""

from __future__ import annotations

import argparse
import copy
import datetime as _datetime
import hashlib
import hmac
import json
import os
import re
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple


VERSION = "3.0.0"
STATUSES = ("verified", "unverified", "ambiguous", "error")

KIND_TO_ENTITY_TYPE = {
    "gene": "gene",
    "protein": "protein",
    "receptor": "protein",
    "kinase": "protein",
    "transcription_factor": "protein",
    "complex": "complex",
    "family": "family",
    "small_molecule": "small_molecule",
    "cell_type": "cell_type",
    "organelle": "organelle",
    "process": "process",
    "transcript": "transcript",
    "rna": "transcript",
    "other": "other",
}

MANUAL_SOURCES = {"GO", "Reactome", "KEGG", "ChEBI", "MGI"}
NETWORK_SOURCES = {"NCBI Gene", "UniProt", "Ensembl", "HGNC"}

_SOURCE_ALIASES = {
    "ncbi": "NCBI Gene",
    "ncbi gene": "NCBI Gene",
    "ncbi_gene": "NCBI Gene",
    "ncbi-gene": "NCBI Gene",
    "entrez": "NCBI Gene",
    "entrez gene": "NCBI Gene",
    "uniprot": "UniProt",
    "uniprotkb": "UniProt",
    "uniport": "UniProt",
    "ensembl": "Ensembl",
    "hgnc": "HGNC",
    "go": "GO",
    "gene ontology": "GO",
    "reactome": "Reactome",
    "kegg": "KEGG",
    "chebi": "ChEBI",
    "mgi": "MGI",
}

_SPECIES_NAMES = {
    "human": ("Homo sapiens", "human"),
    "homo sapiens": ("Homo sapiens", "human"),
    "人": ("Homo sapiens", "human"),
    "人类": ("Homo sapiens", "human"),
    "mouse": ("Mus musculus", "mouse"),
    "mus musculus": ("Mus musculus", "mouse"),
    "小鼠": ("Mus musculus", "mouse"),
    "rat": ("Rattus norvegicus", "rat"),
    "rattus norvegicus": ("Rattus norvegicus", "rat"),
    "大鼠": ("Rattus norvegicus", "rat"),
}

_TAXON_SPECIES = {"9606": "human", "10090": "mouse", "10116": "rat"}


def _text(value: Any) -> Optional[str]:
    """Return a stripped non-empty string, or None."""
    if value is None:
        return None
    value = str(value).strip()
    return value or None


def _string_list(value: Any, field: str) -> List[str]:
    """Normalize a string/list value without reordering or silently splitting it."""
    if value is None:
        return []
    if isinstance(value, str):
        values = [value]
    elif isinstance(value, Sequence) and not isinstance(value, (bytes, bytearray)):
        values = list(value)
    else:
        raise TypeError("%s must be a string or an array of strings" % field)
    result: List[str] = []
    seen = set()
    for item in values:
        item_text = _text(item)
        if item_text is None:
            continue
        if item_text not in seen:
            seen.add(item_text)
            result.append(item_text)
    return result


def _canonical_source(value: Any) -> Optional[str]:
    source = _text(value)
    if source is None:
        return None
    return _SOURCE_ALIASES.get(source.casefold(), source)


def _normalize_species(value: Any) -> Dict[str, Any]:
    """Return exactly the three nullable V3 species fields.

    Common/scientific name pairs for human, mouse, and rat are terminology
    normalization only.  A taxon_id is retained only when explicitly supplied;
    it is never guessed from a species name.
    """
    scientific_name = common_name = taxon_id = None
    if isinstance(value, Mapping):
        scientific_name = _text(value.get("scientific_name"))
        common_name = _text(value.get("common_name"))
        taxon_id = value.get("taxon_id")
        if taxon_id is not None and not _text(taxon_id):
            taxon_id = None
    elif value is not None:
        common_name = _text(value)
    if common_name is None and scientific_name is not None:
        common_name = scientific_name
    probe = (common_name or scientific_name or "").casefold()
    if probe in _SPECIES_NAMES:
        scientific_name, common_name = _SPECIES_NAMES[probe]
    elif scientific_name and scientific_name.casefold() in _SPECIES_NAMES:
        scientific_name, common_name = _SPECIES_NAMES[scientific_name.casefold()]
    return {
        "taxon_id": taxon_id,
        "scientific_name": scientific_name,
        "common_name": common_name,
    }


def _species_key(value: Any) -> Tuple[str, str, str]:
    species = _normalize_species(value)
    taxon = _text(species["taxon_id"]) or ""
    scientific = (species["scientific_name"] or "").casefold()
    common = (species["common_name"] or "").casefold()
    # Names are the portable cache key: an explicitly supplied taxon_id does not
    # prevent a match to an otherwise identical cache species that omits it.
    # Taxon-only objects retain the taxon as their key.  No taxon is inferred.
    return ("" if scientific or common else taxon), scientific, common


def _species_role(entity: Mapping[str, Any]) -> str:
    species = _normalize_species(entity.get("species"))
    names = " ".join(
        (species.get("scientific_name") or "", species.get("common_name") or "")
    ).casefold()
    for role, (scientific, common) in {
        "human": _SPECIES_NAMES["human"],
        "mouse": _SPECIES_NAMES["mouse"],
        "rat": _SPECIES_NAMES["rat"],
    }.items():
        if scientific.casefold() in names or common.casefold() in names.split():
            return role
    taxon = _text(species.get("taxon_id"))
    return _TAXON_SPECIES.get(taxon or "", "unspecified")


def normalize_entity(entity: Mapping[str, Any], defaults: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """Return a V3 entity while deeply retaining every supplied V2 field.

    ``defaults`` supplies missing registry fields (notably ``species``), never
    overrides explicit entity values.  Existing canonical names are retained;
    otherwise canonical_name and original_label come from label.  No database
    identifier, database version, evidence reference, or taxon ID is invented.
    """
    if not isinstance(entity, Mapping):
        raise TypeError("entity must be a JSON object")
    if defaults is None:
        defaults = {}
    if not isinstance(defaults, Mapping):
        raise TypeError("defaults must be a JSON object or None")

    result = copy.deepcopy(dict(entity))
    label = _text(result.get("label"))
    if label is None:
        raise ValueError("entity.label must be a non-empty string")
    result["label"] = label
    kind = _text(result.get("kind")) or "other"
    result["kind"] = kind

    supplied_type = _text(result.get("entity_type"))
    if kind == "other" and supplied_type:
        result["entity_type"] = supplied_type
    else:
        result["entity_type"] = KIND_TO_ENTITY_TYPE.get(kind, supplied_type or kind or "other")
    result["canonical_name"] = _text(result.get("canonical_name")) or label
    result["original_label"] = _text(result.get("original_label")) or label
    result["aliases"] = _string_list(result.get("aliases"), "aliases")

    species_value = result["species"] if "species" in result else defaults.get("species")
    result["species"] = _normalize_species(species_value)

    for field in ("database_id", "database_source", "database_version"):
        if field not in result and field in defaults:
            result[field] = copy.deepcopy(defaults[field])
    result["database_id"] = _text(result.get("database_id"))
    result["database_source"] = _canonical_source(result.get("database_source"))
    # Versions are opaque source metadata; preserve their supplied JSON type.
    if result.get("database_version") is not None and not _text(result.get("database_version")):
        result["database_version"] = None
    else:
        result["database_version"] = copy.deepcopy(result.get("database_version"))

    if "identity_confidence" not in result and "identity_confidence" in defaults:
        result["identity_confidence"] = copy.deepcopy(defaults["identity_confidence"])
    result["identity_confidence"] = copy.deepcopy(result.get("identity_confidence"))

    status = _text(result.get("identity_status") or defaults.get("identity_status")) or "unverified"
    result["identity_status"] = status if status in STATUSES else "unverified"

    refs_value = result.get("evidence_refs", defaults.get("evidence_refs"))
    refs = _string_list(refs_value, "evidence_refs")
    # V2 used singular evidence_ref; retain it and expose it through V3 as well.
    if result.get("evidence_ref") is not None:
        refs = _string_list(refs + _string_list(result.get("evidence_ref"), "evidence_ref"), "evidence_refs")
    result["evidence_refs"] = refs
    return result


def visual_units(text: str) -> float:
    """Approximate SVG text width: CJK/full-width glyphs count double."""
    return sum(1.0 if ord(char) > 0x2E7F else 0.54 for char in text)


def typography(entity: Mapping[str, Any]) -> Dict[str, Any]:
    """Return display typography without mutating the entity.

    Human genes are italic uppercase; mouse and rat genes are italic title
    case.  Proteins (including receptors, kinases, and transcription factors)
    are nonitalic and use uppercase for human/mouse/rat.  Complexes and families
    are always nonitalic and retain their name's case.  Other species and kinds
    retain case rather than receiving an unsupported nomenclature inference.
    """
    if not isinstance(entity, Mapping):
        raise TypeError("entity must be a JSON object")
    kind = _text(entity.get("kind")) or "other"
    supplied_type = _text(entity.get("entity_type"))
    entity_type = supplied_type if kind == "other" and supplied_type else KIND_TO_ENTITY_TYPE.get(kind, supplied_type or kind)
    label = _text(entity.get("canonical_name")) or _text(entity.get("label")) or ""
    species_role = _species_role(entity)
    role = "gene" if entity_type == "gene" else "protein" if entity_type == "protein" else entity_type

    font_style = "normal"
    transform = "none"
    if role == "gene":
        font_style = "italic"
        if species_role == "human":
            label = label.upper()
            transform = "uppercase"
        elif species_role in {"mouse", "rat"}:
            label = label.title()
            transform = "titlecase"
    elif role == "protein":
        if species_role in {"human", "mouse", "rat"}:
            label = label.upper()
            transform = "uppercase"
    # complex/family and every other kind intentionally remain normal/none.

    return {
        "text": label,
        "label": label,
        "font_style": font_style,
        "font_weight": "normal",
        "text_transform": transform,
        "case": transform,
        "entity_type": entity_type,
        "species": species_role,
    }


def _response_bytes(raw_response: Any) -> bytes:
    if isinstance(raw_response, bytes):
        return raw_response
    if isinstance(raw_response, bytearray):
        return bytes(raw_response)
    if isinstance(raw_response, str):
        return raw_response.encode("utf-8")
    return json.dumps(
        raw_response, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def _response_hash(raw_response: Any) -> str:
    return hashlib.sha256(_response_bytes(raw_response)).hexdigest()


def _cache_records(cache: Any) -> List[Mapping[str, Any]]:
    if cache is None:
        return []
    if not isinstance(cache, Mapping) or not isinstance(cache.get("records"), list):
        raise ValueError("cache must be an explicit JSON object with a records array")
    records = []
    for index, record in enumerate(cache["records"]):
        if not isinstance(record, Mapping):
            raise ValueError("cache.records[%d] must be a JSON object" % index)
        records.append(record)
    return records


def _cache_candidates(
    entity: Mapping[str, Any], cache_records: Sequence[Mapping[str, Any]]
) -> List[Tuple[Mapping[str, Any], str]]:
    source = _canonical_source(entity.get("database_source"))
    queries = [entity.get("canonical_name"), entity.get("original_label")]
    queries.extend(entity.get("aliases") or [])
    query_keys = {_text(query).casefold() for query in queries if _text(query)}
    species = _species_key(entity.get("species"))
    matches: List[Tuple[Mapping[str, Any], str]] = []
    for record in cache_records:
        record_source = _canonical_source(record.get("source", record.get("database")))
        query = _text(record.get("query"))
        # An explicit source/database is part of the cache identity key.
        if record_source is None or query is None or query.casefold() not in query_keys:
            continue
        # Species is a required cache key, although null/unspecified is allowed.
        if "species" not in record or _species_key(record.get("species")) != species:
            continue
        if source is not None and record_source != source:
            continue
        matches.append((record, query))
    # Byte-for-byte equivalent duplicate entries do not create false ambiguity.
    unique: Dict[str, Tuple[Mapping[str, Any], str]] = {}
    for record, query in matches:
        key = json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
        unique.setdefault(key, (record, query))
    return list(unique.values())


def _base_record(entity: Dict[str, Any]) -> Dict[str, Any]:
    record = copy.deepcopy(entity)
    record.update(
        {
            "query": entity["canonical_name"],
            "source": entity.get("database_source"),
            "database": entity.get("database_source"),
            "status": "unverified",
            "rationale": "Identity has not been resolved.",
            "query_date": None,
            "url": None,
            "response_sha256": None,
            "raw_response": None,
            "typography": typography(entity),
        }
    )
    return record


def _apply_identity(record: Dict[str, Any], identity: Mapping[str, Any]) -> None:
    """Apply only fields actually present in a cache/network identity record."""
    for field in ("canonical_name", "database_id", "database_version", "query_date", "url", "response_sha256"):
        if field in identity:
            record[field] = copy.deepcopy(identity[field])
    if "raw_response" in identity:
        record["raw_response"] = copy.deepcopy(identity["raw_response"])
    if "evidence_refs" in identity:
        refs = _string_list(identity.get("evidence_refs"), "cache evidence_refs")
        record["evidence_refs"] = _string_list(record.get("evidence_refs", []) + refs, "evidence_refs")
    record["identity_status"] = record["status"]
    record["typography"] = typography(record)


def _from_cache(entity: Dict[str, Any], cached: Mapping[str, Any], matched_query: str) -> Dict[str, Any]:
    record = _base_record(entity)
    source = _canonical_source(cached.get("source", cached.get("database")))
    record["source"] = record["database"] = source
    record["database_source"] = source
    record["query"] = matched_query

    actual_hash = None
    supplied_hash = _text(cached.get("response_sha256"))
    if supplied_hash is not None:
        if "raw_response" not in cached:
            record["status"] = "error"
            record["rationale"] = "Cache record supplies response_sha256 but no raw_response for verification."
        else:
            actual_hash = _response_hash(cached.get("raw_response"))
            if not re.fullmatch(r"[0-9a-fA-F]{64}", supplied_hash):
                record["status"] = "error"
                record["rationale"] = "Cache response_sha256 is not a SHA-256 hexadecimal digest."
            elif not hmac.compare_digest(actual_hash, supplied_hash.lower()):
                record["status"] = "error"
                record["rationale"] = "Cache raw_response does not match response_sha256."
    if record["status"] != "error":
        cached_status = _text(cached.get("status")) or "verified"
        if cached_status not in STATUSES:
            record["status"] = "error"
            record["rationale"] = "Cache record has an invalid identity status: %s" % cached_status
        else:
            record["status"] = cached_status
            record["rationale"] = _text(cached.get("rationale")) or {
                "verified": "Matched an explicit offline cache record by source, query, and species.",
                "unverified": "The matched cache record explicitly leaves this identity unverified.",
                "ambiguous": "The matched cache record explicitly marks this identity ambiguous.",
                "error": "The matched cache record records an identity lookup error.",
            }[cached_status]

    if record["status"] == "verified" and not (
        _text(cached.get("canonical_name")) or _text(cached.get("database_id"))
    ):
        record["status"] = "unverified"
        record["rationale"] = "Cache match contains neither canonical_name nor database_id; verification is insufficient."

    identity = dict(cached)
    if actual_hash is not None:
        identity["response_sha256"] = actual_hash
    _apply_identity(record, identity)
    return record


def _unverified(entity: Dict[str, Any], reason: str, source: Optional[str] = None) -> Dict[str, Any]:
    record = _base_record(entity)
    if source is not None:
        record["source"] = record["database"] = source
    record["status"] = record["identity_status"] = "unverified"
    record["rationale"] = reason
    return record


def _ambiguous_cache(entity: Dict[str, Any], matches: Sequence[Tuple[Mapping[str, Any], str]]) -> Dict[str, Any]:
    record = _base_record(entity)
    record["status"] = record["identity_status"] = "ambiguous"
    record["rationale"] = "Multiple distinct offline cache records match; no entity or identity was merged."
    record["candidates"] = [
        {
            "source": _canonical_source(item.get("source", item.get("database"))),
            "query": item.get("query"),
            "canonical_name": item.get("canonical_name"),
            "database_id": item.get("database_id"),
            "database_version": item.get("database_version"),
            "url": item.get("url"),
        }
        for item, _query in matches
    ]
    return record


def _http_json(url: str, timeout: float) -> Tuple[Any, str]:
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "BiologicalMechanismEntityRegistry/%s" % VERSION,
        },
        method="GET",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read()
    text = raw.decode("utf-8")
    parsed = json.loads(text)
    # Hash the same canonical JSON representation used for offline cache checks,
    # so a network result can be saved and verified later without the transport
    # bytes (whose insignificant whitespace/key order may differ).
    return parsed, _response_hash(parsed)


def _query_ncbi(entity: Mapping[str, Any], timeout: float) -> Tuple[str, Dict[str, Any]]:
    query = entity["canonical_name"]
    species = entity["species"].get("scientific_name")
    escaped = query.replace('"', "")
    term = '"%s"[All Names]' % escaped
    if species:
        term += ' AND "%s"[Organism]' % species.replace('"', "")
    params = urllib.parse.urlencode({"db": "gene", "term": term, "retmode": "json", "retmax": "20"})
    url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?" + params
    raw, digest = _http_json(url, timeout)
    ids = raw.get("esearchresult", {}).get("idlist", [])
    ids = [_text(value) for value in ids if _text(value)]
    result: Dict[str, Any] = {"url": url, "raw_response": raw, "response_sha256": digest}
    if len(ids) == 1:
        result.update(
            status="verified",
            rationale="NCBI Gene esearch returned exactly one identifier for the exact-name/species query.",
            database_id=ids[0],
        )
    elif ids:
        result.update(status="ambiguous", rationale="NCBI Gene returned multiple identifiers; no automatic merge was performed.", candidates=[{"source": "NCBI Gene", "database_id": value} for value in ids])
    else:
        result.update(status="unverified", rationale="NCBI Gene returned no identifier for the exact-name/species query.")
    return url, result


def _query_uniprot(entity: Mapping[str, Any], timeout: float) -> Tuple[str, Dict[str, Any]]:
    query = entity["canonical_name"].replace('"', "")
    expression = '(gene_exact:"%s")' % query
    species = entity["species"].get("scientific_name")
    if species:
        expression += ' AND (organism_name:"%s")' % species.replace('"', "")
    params = urllib.parse.urlencode(
        {
            "query": expression,
            "format": "json",
            "size": "20",
            "fields": "accession,id,gene_names,protein_name,organism_name",
        }
    )
    url = "https://rest.uniprot.org/uniprotkb/search?" + params
    raw, digest = _http_json(url, timeout)
    entries = raw.get("results", [])
    result: Dict[str, Any] = {"url": url, "raw_response": raw, "response_sha256": digest}

    def candidate(entry: Mapping[str, Any]) -> Dict[str, Any]:
        genes = entry.get("genes") or []
        gene_name = None
        if genes and isinstance(genes[0], Mapping):
            gene_name = (genes[0].get("geneName") or {}).get("value")
        description = entry.get("proteinDescription") or {}
        recommended = description.get("recommendedName") or {}
        protein_name = (recommended.get("fullName") or {}).get("value")
        return {
            "source": "UniProt",
            "database_id": entry.get("primaryAccession"),
            "canonical_name": protein_name or gene_name,
            "entry_name": entry.get("uniProtkbId"),
        }

    candidates = [candidate(entry) for entry in entries if isinstance(entry, Mapping)]
    if len(candidates) == 1:
        result.update(
            status="verified",
            rationale="UniProt returned exactly one entry for the exact-gene/species query.",
            database_id=candidates[0]["database_id"],
            canonical_name=candidates[0]["canonical_name"] or entity["canonical_name"],
        )
    elif candidates:
        result.update(status="ambiguous", rationale="UniProt returned multiple entries; no automatic merge was performed.", candidates=candidates)
    else:
        result.update(status="unverified", rationale="UniProt returned no entry for the exact-gene/species query.")
    return url, result


def _query_ensembl(entity: Mapping[str, Any], timeout: float) -> Tuple[str, Dict[str, Any]]:
    species = entity["species"].get("scientific_name")
    if not species:
        raise ValueError("Ensembl symbol lookup requires a normalized scientific species name")
    species_path = species.casefold().replace(" ", "_")
    url = "https://rest.ensembl.org/xrefs/symbol/%s/%s?content-type=application/json" % (
        urllib.parse.quote(species_path, safe=""),
        urllib.parse.quote(entity["canonical_name"], safe=""),
    )
    raw, digest = _http_json(url, timeout)
    if not isinstance(raw, list):
        raise ValueError("Ensembl response is not an array")
    candidates = [
        {
            "source": "Ensembl",
            "database_id": item.get("id"),
            "canonical_name": item.get("display_id") or entity["canonical_name"],
            "type": item.get("type"),
            "description": item.get("description"),
        }
        for item in raw
        if isinstance(item, Mapping) and _text(item.get("id"))
    ]
    result: Dict[str, Any] = {"url": url, "raw_response": raw, "response_sha256": digest}
    if len(candidates) == 1:
        result.update(
            status="verified",
            rationale="Ensembl symbol xref returned exactly one identifier.",
            database_id=candidates[0]["database_id"],
            canonical_name=candidates[0]["canonical_name"],
        )
    elif candidates:
        result.update(status="ambiguous", rationale="Ensembl returned multiple identifiers; no automatic merge was performed.", candidates=candidates)
    else:
        result.update(status="unverified", rationale="Ensembl returned no identifier for the symbol/species query.")
    return url, result


def _query_hgnc(entity: Mapping[str, Any], timeout: float) -> Tuple[str, Dict[str, Any]]:
    if _species_role(entity) != "human":
        raise ValueError("HGNC symbol lookup is restricted to human entities")
    url = "https://rest.genenames.org/search/symbol/" + urllib.parse.quote(entity["canonical_name"], safe="")
    raw, digest = _http_json(url, timeout)
    response = raw.get("response", {})
    docs = response.get("docs", [])
    query_key = entity["canonical_name"].casefold()
    candidates = [
        {
            "source": "HGNC",
            "database_id": item.get("hgnc_id"),
            "canonical_name": item.get("symbol"),
            "name": item.get("name"),
        }
        for item in docs
        if isinstance(item, Mapping)
        and _text(item.get("hgnc_id"))
        and _text(item.get("symbol"))
        and item["symbol"].casefold() == query_key
    ]
    result: Dict[str, Any] = {"url": url, "raw_response": raw, "response_sha256": digest}
    if len(candidates) == 1:
        result.update(
            status="verified",
            rationale="HGNC returned exactly one exact symbol match.",
            database_id=candidates[0]["database_id"],
            canonical_name=candidates[0]["canonical_name"],
        )
    elif candidates:
        result.update(status="ambiguous", rationale="HGNC returned multiple exact symbol matches; no automatic merge was performed.", candidates=candidates)
    else:
        result.update(status="unverified", rationale="HGNC returned no exact symbol match.")
    return url, result


_NETWORK_QUERIES = {
    "NCBI Gene": _query_ncbi,
    "UniProt": _query_uniprot,
    "Ensembl": _query_ensembl,
    "HGNC": _query_hgnc,
}


def _default_network_source(entity: Mapping[str, Any]) -> Optional[str]:
    if entity.get("entity_type") == "gene":
        return "HGNC" if _species_role(entity) == "human" else "NCBI Gene"
    if entity.get("entity_type") == "protein":
        return "UniProt"
    return None


def _from_network(entity: Dict[str, Any], source: str, timeout: float) -> Dict[str, Any]:
    record = _base_record(entity)
    record["source"] = record["database"] = source
    record["database_source"] = source
    record["query_date"] = _datetime.datetime.now(_datetime.timezone.utc).date().isoformat()
    try:
        url, result = _NETWORK_QUERIES[source](entity, timeout)
        record["url"] = url
        record["status"] = result.get("status", "error")
        record["rationale"] = result.get("rationale", "Network identity query returned no status.")
        if "candidates" in result:
            record["candidates"] = copy.deepcopy(result["candidates"])
        _apply_identity(record, result)
    except Exception as exc:  # Network and remote-schema failures are per-entity data, never fatal.
        record["status"] = record["identity_status"] = "error"
        record["rationale"] = "%s identity query failed: %s: %s" % (source, type(exc).__name__, exc)
        record["error"] = {"type": type(exc).__name__, "message": str(exc)}
    return record


def resolve_entities(
    entities: Iterable[Mapping[str, Any]],
    cache: Optional[Mapping[str, Any]] = None,
    allow_network: bool = False,
    query_timeout: float = 15,
) -> Dict[str, Any]:
    """Resolve each entity independently and return records/status/summary/mode.

    Offline operation is deterministic: no clock value is generated and equal
    inputs produce byte-equivalent JSON when serialized deterministically.  A
    cache miss is explicitly unverified.  Network errors set an error record and
    processing continues.  The output always has one record per input item.
    """
    if isinstance(entities, (str, bytes, Mapping)) or not isinstance(entities, Iterable):
        raise TypeError("entities must be an iterable of entity JSON objects")
    try:
        timeout = float(query_timeout)
    except (TypeError, ValueError):
        raise ValueError("query_timeout must be a positive finite number")
    if not (timeout > 0) or timeout == float("inf"):
        raise ValueError("query_timeout must be a positive finite number")
    cache_records = _cache_records(cache)

    records: List[Dict[str, Any]] = []
    cache_hits = 0
    network_attempts = 0
    for index, raw_entity in enumerate(entities):
        try:
            entity = normalize_entity(raw_entity)
        except Exception as exc:
            records.append(
                {
                    "id": _text(raw_entity.get("id")) if isinstance(raw_entity, Mapping) else None,
                    "status": "error",
                    "identity_status": "error",
                    "rationale": "Invalid entity at index %d: %s: %s" % (index, type(exc).__name__, exc),
                    "query_date": None,
                    "url": None,
                    "response_sha256": None,
                }
            )
            continue

        matches = _cache_candidates(entity, cache_records)
        if len(matches) > 1:
            record = _ambiguous_cache(entity, matches)
            cache_hits += 1
        elif len(matches) == 1:
            record = _from_cache(entity, matches[0][0], matches[0][1])
            cache_hits += 1
        else:
            source = _canonical_source(entity.get("database_source"))
            if not allow_network:
                if source in MANUAL_SOURCES:
                    reason = "%s is manual/pending and no matching offline cache record was supplied." % source
                else:
                    reason = "No matching offline cache record; network access is disabled."
                record = _unverified(entity, reason, source)
            else:
                selected_source = source or _default_network_source(entity)
                if selected_source in MANUAL_SOURCES:
                    record = _unverified(
                        entity,
                        "%s is manual/pending for network resolution; provide an offline cache record for verification." % selected_source,
                        selected_source,
                    )
                elif selected_source in NETWORK_SOURCES:
                    network_attempts += 1
                    record = _from_network(entity, selected_source, timeout)
                elif selected_source:
                    record = _unverified(
                        entity,
                        "No network resolver is implemented for source %s; use an explicit offline cache record." % selected_source,
                        selected_source,
                    )
                else:
                    record = _unverified(
                        entity,
                        "No cache match and no safe default identity source for this entity_type; specify database_source or supply a cache record."
                    )
        record["identity_status"] = record["status"]
        records.append(record)

    counts = Counter(record.get("status", "error") for record in records)
    if counts["error"]:
        overall = "error"
    elif counts["ambiguous"]:
        overall = "ambiguous"
    elif counts["unverified"] or not records:
        overall = "unverified"
    else:
        overall = "verified"
    summary = {
        "total": len(records),
        "verified": counts["verified"],
        "unverified": counts["unverified"],
        "ambiguous": counts["ambiguous"],
        "error": counts["error"],
        "cache_hits": cache_hits,
        "network_attempts": network_attempts,
        "merged_entities": 0,
    }
    return {
        "version": VERSION,
        "mode": "online" if allow_network else "offline",
        "offline": not allow_network,
        "offline_mode": not allow_network,
        "records": records,
        "status": overall,
        "summary": summary,
    }


def _read_json(path: str) -> Any:
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def _input_entities(document: Any) -> List[Mapping[str, Any]]:
    if isinstance(document, list):
        return document
    if isinstance(document, Mapping) and isinstance(document.get("entities"), list):
        entities = copy.deepcopy(document["entities"])
        # A single mechanism-wide species is a default, never an override.
        species = document.get("species")
        if isinstance(species, list) and len(species) == 1:
            for entity in entities:
                if isinstance(entity, dict) and "species" not in entity:
                    entity["species"] = copy.deepcopy(species[0])
        return entities
    raise ValueError("input must be an entity array or a mechanism object containing an entities array")


def _atomic_write_json(path: str, document: Mapping[str, Any]) -> None:
    """Atomically write deterministic UTF-8 JSON beside the requested output."""
    destination = os.path.abspath(path)
    directory = os.path.dirname(destination) or os.curdir
    os.makedirs(directory, exist_ok=True)
    payload = json.dumps(document, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n"
    descriptor, temporary = tempfile.mkstemp(prefix=".entity_registry.", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, destination)
    except Exception:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Normalize and resolve V3 biological entity identities.")
    parser.add_argument("--input", required=True, help="Mechanism JSON or an entity-list JSON file")
    parser.add_argument("--output", required=True, help="Destination registry JSON (written atomically)")
    parser.add_argument("--cache", help="Explicit offline cache JSON object with a records array")
    parser.add_argument("--allow-network", action="store_true", help="Permit NCBI Gene, UniProt, Ensembl, and HGNC GET queries")
    parser.add_argument("--timeout", type=float, default=15, help="Per-request network timeout in seconds (default: 15)")
    args = parser.parse_args(argv)

    document = _read_json(args.input)
    cache = _read_json(args.cache) if args.cache else None
    registry = resolve_entities(
        _input_entities(document), cache=cache, allow_network=args.allow_network, query_timeout=args.timeout
    )
    _atomic_write_json(args.output, registry)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
