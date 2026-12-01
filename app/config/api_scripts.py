"""Single source of defaults for the bounded Python scripting runtime."""
from dataclasses import asdict, dataclass
import math


@dataclass(frozen=True)
class ScriptLimits:
    timeout: float = 3.0
    max_source_bytes: int = 32768
    max_steps: int = 10000
    max_value_bytes: int = 262144
    max_log_bytes: int = 16384


def script_limits(config=None):
    values = asdict(ScriptLimits())
    if config is not None:
        for key, default in values.items():
            value = config.get('API_SCRIPT_' + key.upper(), default)
            value = float(value) if key == 'timeout' else int(value)
            if not math.isfinite(value) or value <= 0:
                raise ValueError('API_SCRIPT_' + key.upper() + ' must be positive')
            values[key] = value
    return values
