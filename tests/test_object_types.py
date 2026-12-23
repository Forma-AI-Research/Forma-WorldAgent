from copy import deepcopy
from pathlib import Path

import pytest

from forma import __version__
from forma.object_types import ObjectType, RESERVED_TYPES, SUPPORTED_TYPES, classify_objects


def test_release_definitions():
    assert __version__ == (Path(__file__).resolve().parents[1] / "VERSION").read_text().strip()
    assert SUPPORTED_TYPES == {"rigid", "articulated"}
    assert RESERVED_TYPES == {"deformable", "flexible"}
    assert SUPPORTED_TYPES | RESERVED_TYPES == set(ObjectType)


@pytest.mark.parametrize("kind", ["hinge", "slide"])
@pytest.mark.parametrize("reverse", [True, False])
def test_classify_by_root(kind, reverse):
    bodies = [
        dict(id="case", root="case", joint=None, mass=0),
        dict(id="front", root="case", joint=dict(type=kind, parent="case")),
        dict(id="pillow", root="pillow", joint=None, mass=0.8),
        dict(id="shelf", root="shelf", joint=None, mass=0),
    ]
    scene = {"bodies": [dict(body, module="group") for body in bodies]}
    if reverse:
        scene["bodies"].reverse()
    original = deepcopy(scene)
    assert classify_objects(scene) == {
        "case": ObjectType.ARTICULATED,
        "pillow": ObjectType.RIGID,
        "shelf": ObjectType.RIGID,
    }
    assert scene == original


def test_unknown_joint_is_not_silently_classified():
    with pytest.raises(ValueError, match="Unsupported joint"):
        classify_objects({"bodies": [dict(root="assembly", joint=dict(type="unknown"))]})


def test_recognition_to_modeling():
    from forma.director import normalize
    from forma.object_types import plan_object_types, sync_modeling_types
    from forma.interaction import resolve

    group = dict(id="seat", title="seat", box=[0, 0, 900, 900], nominal=[1, 1, 1],
                 evidence="", motion="", hinges=1, slides=1, strokes=1,
                 loose=[dict(name="seat", physical_type="articulated"),
                        dict(name="soft-pad", physical_type="deformable")],
                 installed=[dict(name="rail", physical_type="flexible")])
    module, = normalize([group], set())
    plan = dict(modules=[dict(id="shell"), module], approximations=[])
    actions = [dict(module="seat", parent="rail", role="sliding", child="cloth", requires=[]),
               dict(module="seat", parent="seat", role="swivel", child="back", requires=[])]
    additions = [dict(module="seat", name="cup", physical_type="rigid",
                      box=[1, 1, 100, 100], description="cup")]
    resolve(plan, {}, dict(actions=actions, additions=additions, assumptions=[]))
    old = deepcopy(module)
    types = plan_object_types(module)
    assert module == old
    assert types == {
        "seat": dict(physical_type="articulated", modeling_type="articulated"),
        "softpad": dict(physical_type="deformable", modeling_type="rigid"),
        "rail": dict(physical_type="flexible", modeling_type="articulated"),
        "cup": dict(physical_type="rigid", modeling_type="rigid"),
    }
    module.pop("actions")
    module["object_types"] = plan_object_types(module)
    scene = dict(bodies=[dict(root="seat_rail", joint=dict(type="slide"))])
    sync_modeling_types(plan, scene)
    assert module["object_types"]["rail"] == types["rail"]
    assert scene == dict(bodies=[dict(root="seat_rail", joint=dict(type="slide"))])


def test_recognition_schemas():
    from forma.director import INDEX, V08_CHECK
    from forma.interaction import DETAILS
    for schema, field in [(INDEX, "groups"), (V08_CHECK, "missed")]:
        root = schema["properties"][field]["items"]["properties"]
        for key in ("loose", "installed"):
            item = root[key]["items"]
            assert "physical_type" in item["required"]
            assert set(item["properties"]["physical_type"]["enum"]) == set(ObjectType)
    assert "physical_type" in DETAILS["properties"]["additions"]["items"]["required"]
