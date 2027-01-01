from __future__ import annotations

import json
import struct
from pathlib import Path

import numpy as np
import pytest

from body_map_config import BODY_PARTS

MODELS = Path(__file__).resolve().parent.parent / "web/src/body/models"
DRAWN = {"heart", "lungs", "brain", "liver", "kidneys", "stomach_intestines", "pancreas", "thyroid", "lymph_nodes"}
FORMS = {"reproductive_male", "reproductive_female", "reproductive_organs"}


def shapes(layer: str) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    data = (MODELS / f"{layer}.bin").read_bytes()
    size = struct.unpack_from("<I", data)[0]
    offset, found = 4 + size, {}
    for head in json.loads(data[4 : 4 + size]):
        points = np.frombuffer(data, "<u2", head["points"], offset).reshape(-1, 3) / 65535 * head["span"] + head["at"]
        offset += -(-head["points"] * 2 // 4) * 4
        width = 4 if head["wide"] else 2
        corners = np.frombuffer(data, f"<u{width}", head["corners"], offset)
        offset += -(-head["corners"] * width // 4) * 4
        found[head["name"]] = points, corners
    assert offset == len(data)
    return found


@pytest.mark.parametrize("layer", ["organs", "skin", "bones", "muscles", "vessels"])
def test_every_shape_is_whole_and_inside_the_body(layer):
    for name, (points, corners) in shapes(layer).items():
        assert corners.max() < len(points), name
        assert (points.min(axis=0) > (-360, -260, -120)).all(), name
        assert (points.max(axis=0) < (360, 120, 1680)).all(), name


def test_every_part_of_the_body_can_be_drawn():
    assert set(shapes("organs")) == DRAWN | FORMS
    layers = {"skin", "bones", "muscles"}
    assert {name for layer in layers for name in shapes(layer)} == layers
    assert set(BODY_PARTS) == DRAWN | layers | {"reproductive_organs", "general_body"}
