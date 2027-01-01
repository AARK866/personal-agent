"""Allow bounded string constraints for the current two local handlers."""
from copy import deepcopy

from jsonschema import Draft202012Validator


def effective_schema(base: dict, custom: dict) -> dict:
    """Tenant declarations may narrow the handler contract, never replace it."""
    result = deepcopy(base)
    if not isinstance(custom, dict) or set(custom) - {
        "type", "properties", "required", "additionalProperties"
    }:
        raise ValueError("Unsupported schema")
    if custom.get("type", "object") != "object" or custom.get("additionalProperties", False) is not False:
        raise ValueError("Expected a closed object")
    fields = result["properties"]
    properties = custom.get("properties", {})
    required = custom.get("required", [])
    if not isinstance(properties, dict) or not isinstance(required, list):
        raise ValueError("Invalid fields")
    if any(not isinstance(key, str) or key not in fields for key in required):
        raise ValueError("Unknown required field")
    if len(set(required)) != len(required):
        raise ValueError("Duplicate required field")
    if required:
        result["required"] = sorted(set(result.get("required", [])) | set(required))
    for key, spec in properties.items():
        if key not in fields or not isinstance(spec, dict) or set(spec) - {
            "type", "minLength", "maxLength", "enum", "default", "description"
        }:
            raise ValueError("Unsupported field")
        field = fields[key]
        if spec.get("type", "string") != "string" or field["type"] != "string":
            raise ValueError("Invalid type")
        for bound in ("minLength", "maxLength"):
            if bound in spec and (type(spec[bound]) is not int or not 0 <= spec[bound] <= 20000):
                raise ValueError("Invalid length")
        low = max(field.get("minLength", 0), spec.get("minLength", 0))
        high = min(field.get("maxLength", 20000), spec.get("maxLength", 20000))
        if low > high:
            raise ValueError("Incompatible lengths")
        field.update(minLength=low, maxLength=high)
        if "description" in spec:
            if not isinstance(spec["description"], str) or len(spec["description"]) > 256:
                raise ValueError("Invalid description")
            field["description"] = spec["description"]
        if "enum" in spec:
            values = spec["enum"]
            if (not isinstance(values, list) or not 1 <= len(values) <= 50
                    or any(not isinstance(v, str) or not low <= len(v) <= min(high, 256) for v in values)
                    or len(set(values)) != len(values)):
                raise ValueError("Invalid choices")
            field["enum"] = values.copy()
        if "default" in spec and ("default" not in field or field["default"] != spec["default"]):
            raise ValueError("Cannot change handler defaults")
        if "default" in field and not Draft202012Validator(field).is_valid(field["default"]):
            if key not in result.get("required", []):
                raise ValueError("Default outside choices")
            del field["default"]
    return result
