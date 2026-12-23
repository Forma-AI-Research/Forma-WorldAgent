"""Physical representations in Forma-WorldAgent 1.0. No simulation dependencies."""

from enum import StrEnum


class ObjectType(StrEnum):
    RIGID = "rigid"
    ARTICULATED = "articulated"
    DEFORMABLE = "deformable"
    FLEXIBLE = "flexible"


SUPPORTED_TYPES = frozenset({ObjectType.RIGID, ObjectType.ARTICULATED})
RESERVED_TYPES = frozenset({ObjectType.DEFORMABLE, ObjectType.FLEXIBLE})


def classify_objects(scene: dict) -> dict[str, ObjectType]:
    """Return one label per physical root without modifying the scene.

    A module may contain several independent objects. A joint on any link
    makes the whole assembly articulated, even when its base is fixed.
    """
    labels = {}
    for body in scene["bodies"]:
        root = body["root"]
        joint = body["joint"]
        if joint is None:
            labels.setdefault(root, ObjectType.RIGID)
        elif joint["type"] in ("hinge", "slide"):
            labels[root] = ObjectType.ARTICULATED
        else:
            raise ValueError(f"Unsupported joint type for {root}: {joint['type']}")
    return labels


RECOGNITION = """For every independent root give its name and physical_type based on its real-world behavior.
Use rigid for shape-preserving objects, articulated for rigid mechanisms with moving links,
deformable for compressible volumes such as cushions, flexible for draping or bending sheets and cables.
For a curtain and its track use flexible for the curtain assembly. A fabric finish alone does not make
a rigid product flexible. Keep all original root, mounting and motion rules independent of this label."""


def plan_object_types(module):
    """Resolve the 1.0 representation without changing the inventory or its actions."""
    labels = module.get("physical_types", {})
    owners = {a["parent"] for a in module.get("actions", [])}
    roots = module["loose"] + module["installed"]
    result = {}
    for name in roots:
        physical = labels.get(name)
        if "actions" in module:
            jointed = name in owners
        else:
            # Direct authoring has only group counts until the program is built.
            jointed = physical == ObjectType.ARTICULATED or (
                len(roots) == 1 and (module["min_hinges"] or module["min_slides"])
            )
        model = ObjectType.ARTICULATED if jointed else ObjectType.RIGID
        result[name] = dict(physical_type=physical or model, modeling_type=model)
    return result


def sync_modeling_types(plan, scene):
    """Record the authored joints for each planned root, including direct authoring."""
    if not any(m.get("object_types") for m in plan["modules"]):
        return
    actual = classify_objects(scene)
    for module in plan["modules"]:
        for name, row in module.get("object_types", {}).items():
            key = module["id"] + "_" + name
            if key in actual:
                row["modeling_type"] = actual[key]
