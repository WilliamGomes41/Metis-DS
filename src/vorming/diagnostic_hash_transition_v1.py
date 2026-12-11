"""Exact validator source sets for equivalent validation rules."""

# Previous is main 8fa6c885. The replay gate also requires the same Python
# version and independently checks the recorded payload hashes on replay.
PREVIOUS_SOURCES = "a7639d2870056332d1f9c83e040849db8ea32dccb655a0797a3ae53adb0125a1"
CENTRALIZED_SOURCES = "04bf76f28a801e8ce0faf4b36338c2e6d490d5e7b60fc2e517c912d226373b41"
# The accounting-rule and context-validation moves preserve the recorded proof.
CARD_SOURCE_RULES = "13d3ec968f95c8d3ebbc84cadf261e0d6aae6e94246bfbd3d5eaad37311f68e9"

# The source readers and field binding rules moved without changing their validation.
FORMATION_SOURCE_RULES = "f47876cbe1f240487c6fe1c730cb21b1ab6d013aa06c32f6f8b6b739d744f32f"

# The last import cleanup preserves the exact Review source proof.
ACYCLIC_SOURCE_RULES = "39e8134150f785fb86b5a5c6f214d2834e5e6f2007fe9ccc5e73f2a68cc493db"
