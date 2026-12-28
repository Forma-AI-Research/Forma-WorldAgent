"""Shared visual checks for the gate, image review and exported protocol."""
FIELD_TARGETS=dict(floor=86,walls=86,overhead=84,illumination=87)

def visual_criteria(actions_frozen):
    rules=dict(average_gte=78,min_gte=68,layout_structure_gte=75,no_major_or_critical=True)
    if actions_frozen:
        rules.update(average_gte=86,materials_lighting_gte=85,no_missing=True,
                     fields_gte=dict(FIELD_TARGETS))
    return rules
