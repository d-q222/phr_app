from __future__ import annotations

from dataclasses import replace

import pytest

import body_map_config as config


def _targets(mapping, attribute):
    return {relationship.id: relationship.relationship_strength for relationship in getattr(mapping, attribute)}


def test_ast_mapping_preserves_multisystem_uncertainty():
    mapping = config.get_default_record_mapping("AST")
    assert _targets(mapping, "body_parts") == {
        "liver": "primary",
        "heart": "secondary",
        "muscles": "secondary",
    }
    assert _targets(mapping, "body_systems") == {
        "gastrointestinal_hepatobiliary": "primary",
        "cardiovascular": "secondary",
        "musculoskeletal": "secondary",
    }
    assert mapping.relevance_type == "injury_marker"
    assert mapping.confidence == "medium"


@pytest.mark.parametrize(
    "record_name",
    [
        "  LDL-CHOLESTEROL ",
        "hdl/cholesterol",
        "estimated-glomerular filtration rate",
        "hemoglobin-A1c",
        "Alanine Aminotransferase",
        "aspartate_aminotransferase",
        "white-blood-cell-count",
        "C reactive protein",
    ],
)
def test_lookup_resolves_supported_aliases_and_normalization(record_name):
    assert config.get_default_record_mapping(record_name) is not None


@pytest.mark.parametrize("record_name", ["", "   ", "troponin", "LD", "random glucose note", None])
def test_lookup_returns_none_for_unknown_names(record_name):
    assert config.get_default_record_mapping(record_name) is None


def test_bare_uppercase_egfr_remains_unmapped_as_ambiguous():
    assert config.get_default_record_mapping("EGFR") is None
    assert config.get_default_record_mapping("eGFR") is not None


def test_mapping_rejects_invalid_configuration():
    valid = config.get_default_record_mapping("LDL")
    invalid_mappings = (
        replace(valid, body_parts=()),
        replace(valid, body_parts=(config.MappingRelationship("unknown", "primary"),)),
        replace(valid, body_systems=(config.MappingRelationship("unknown", "primary"),)),
        replace(valid, relevance_type="unknown"),
        replace(valid, confidence="unknown"),
        replace(valid, body_parts=(config.MappingRelationship("heart", "tertiary"),)),
    )
    for mapping in invalid_mappings:
        with pytest.raises(ValueError):
            config.validate_record_mapping(mapping)


def test_mapping_registry_rejects_alias_collisions():
    mapping = config.get_default_record_mapping("LDL")
    definitions = (
        config.RecordMappingDefinition("first", ("same-name",), mapping),
        config.RecordMappingDefinition("second", ("same name",), mapping),
    )
    with pytest.raises(ValueError, match="collision"):
        config.build_record_mapping_registry(definitions)
