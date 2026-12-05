# Recipe: mspcrosswalk lookups as tools

[mspcrosswalk](https://github.com/Ruderali/mspcrosswalk) (0.3.1 or later) has three plain
functions made for tool layers: `describe_company`, `describe_device` and `describe_subunit`.
Each takes a `Crosswalk` plus explicit parameters and returns a JSON-safe dict: the merged
record, which platform supplied each field, every platform's own record, conflicts, and the
platforms the entity isn't linked on. An unknown ID raises `NotFoundError`, which `Toolkit.call`
returns as an `error` result.

The first parameter, `cw`, is a live object, not something a model can pass. Bind it before
registering.

## With a closure (recommended)

A small wrapper keeps everything `add_function` reads: the name, the docstring (summary and
`Args:` descriptions) and the type hints, so the input schema is fully typed.

```python
from typing import List, Optional

from mcpyse import Toolkit
from mspcrosswalk import describe_company, describe_device, describe_subunit


def crosswalk_tools(tk: Toolkit, cw) -> None:
    """Register read-only crosswalk lookups bound to one Crosswalk."""

    def crosswalk_device(platform: str, native_id: str, fill_order: Optional[List[str]] = None) -> dict:
        """Describe a device across every platform it is linked on.

        Args:
            platform: Platform to anchor on, e.g. "ncentral". Its values win.
            native_id: That platform's ID for the device.
            fill_order: Platforms that fill gaps, in order. Omit for the default.
        """
        return describe_device(cw, platform, native_id, fill_order)

    def crosswalk_company(platform: str, native_id: str, fill_order: Optional[List[str]] = None) -> dict:
        """Describe a company across every platform it is linked on.

        Args:
            platform: Platform to anchor on, e.g. "autotask". Its values win.
            native_id: That platform's ID for the company.
            fill_order: Platforms that fill gaps, in order. Omit for the default.
        """
        return describe_company(cw, platform, native_id, fill_order)

    def crosswalk_subunit(platform: str, native_id: str, fill_order: Optional[List[str]] = None) -> dict:
        """Describe a subunit (an RMM site) across every platform it is linked on.

        Args:
            platform: Platform to anchor on, e.g. "dattormm". Its values win.
            native_id: That platform's ID for the subunit.
            fill_order: Platforms that fill gaps, in order. Omit for the default.
        """
        return describe_subunit(cw, platform, native_id, fill_order)

    for fn in (crosswalk_device, crosswalk_company, crosswalk_subunit):
        tk.add_function(fn, tier="read")
```

Then:

```python
tk = Toolkit(name="estate", max_tier="read")
crosswalk_tools(tk, cw)          # cw: a Crosswalk you've already populated

tk.call("crosswalk_device", {"platform": "ncentral", "native_id": "1001"})
# ToolResult(outcome='ok', content={'kind': 'device', 'merged': {...}, 'field_sources': {...},
#            'sources': {...}, 'conflicts': [...], 'unlinked_platforms': [...]})

tk.call("crosswalk_device", {"platform": "ncentral", "native_id": "nope"})
# ToolResult(outcome='error', error="NotFoundError: No device with ncentral ID 'nope'")
```

The generated schema for `crosswalk_device`:

```json
{"type": "object",
 "properties": {
   "platform": {"type": "string", "description": "Platform to anchor on, e.g. \"ncentral\". Its values win."},
   "native_id": {"type": "string", "description": "That platform's ID for the device."},
   "fill_order": {"type": "array", "items": {"type": "string"},
                  "description": "Platforms that fill gaps, in order. Omit for the default."}},
 "required": ["platform", "native_id"],
 "additionalProperties": false}
```

The wrappers leave out `include_raw`. Vendor raw tails can be large and may hold fields you'd
rather not show a model; add it as a parameter if you want it.

## With `functools.partial`

`partial(describe_device, cw)` works, but a partial has no `__name__`, carries `partial`'s own
docstring, and `typing.get_type_hints` can't read through it, so every parameter's type comes
out as "any". Pass the name, description and tier yourself:

```python
from functools import partial

tk.add_function(partial(describe_device, cw), tier="read", name="crosswalk_device",
                description="Describe a device across every platform it is linked on.")
```

Bind `cw` positionally. `partial(describe_device, cw=cw)` leaves `cw` in the signature as a
keyword argument, and it shows up in the schema.

## Tier

All three functions only read the identity table and never call a platform API, so `read` is
the right tier. Name your wrappers with a read verb (`get_`, `describe_`, ...) if you'd rather
let `infer_tier` pick it; names it doesn't recognise default to high risk.
