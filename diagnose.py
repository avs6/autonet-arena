"""Compatibility CLI for the Deep Agents adapter."""

import json
from anl4.harness.runner import investigate

if __name__ == "__main__":
    print(json.dumps(investigate(), indent=2))
