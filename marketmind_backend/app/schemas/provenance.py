"""Provenance vocabulary: where a value came from.

Every important result carries one of these labels so the UI never shows
simulated, estimated or user-typed values as real platform data.

  REAL_PLATFORM_API  fetched from (or confirmed by) a social platform's official API
  REAL_LLM           written by a configured remote LLM (openai_compatible provider)
  REAL_LOCAL_MODEL   produced by a model running in this backend (XLM-R sentiment, local LLM)
  USER_PROVIDED      typed or imported by the user (e.g. copied from platform reports)
  SIMULATED          generated for development/demo; nothing real happened
  ESTIMATED          a benchmark, default or projection, not a measurement
  UNAVAILABLE        the value does not exist or the platform does not provide it
  RULE_BASED         deterministic rules/templates in this backend (team strategy code, templates,
                     recommendation rules). Added because templates are neither an LLM nor real data.
"""

from __future__ import annotations

from enum import Enum
from typing import Optional


class Provenance(str, Enum):
    REAL_PLATFORM_API = "REAL_PLATFORM_API"
    REAL_LLM = "REAL_LLM"
    REAL_LOCAL_MODEL = "REAL_LOCAL_MODEL"
    USER_PROVIDED = "USER_PROVIDED"
    SIMULATED = "SIMULATED"
    ESTIMATED = "ESTIMATED"
    UNAVAILABLE = "UNAVAILABLE"
    RULE_BASED = "RULE_BASED"


_DATA_SOURCE = {"real": Provenance.REAL_PLATFORM_API, "manual": Provenance.USER_PROVIDED,
                "simulated": Provenance.SIMULATED}


def from_data_source(data_source: Optional[str]) -> Provenance:
    return _DATA_SOURCE.get(data_source or "", Provenance.UNAVAILABLE)


def from_data_label(label: Optional[str]) -> list[str]:
    """Agent 3 data labels: real | manual | real+manual | simulated | unavailable."""
    if not label or label == "unavailable":
        return [Provenance.UNAVAILABLE.value]
    return [from_data_source(part).value for part in label.split("+")]


def from_generated_by(generated_by: Optional[str]) -> Provenance:
    if not generated_by:
        return Provenance.UNAVAILABLE
    if generated_by.startswith("llm:transformers_local"):
        return Provenance.REAL_LOCAL_MODEL
    if generated_by.startswith("llm:"):
        return Provenance.REAL_LLM
    return Provenance.RULE_BASED  # "template"


def execution_provenance(db_status: str, simulated_at: Optional[str], execution_mode: Optional[str]) -> Provenance:
    if db_status == "Published" and execution_mode == "live":
        return Provenance.REAL_PLATFORM_API
    if simulated_at:
        return Provenance.SIMULATED
    return Provenance.UNAVAILABLE  # not executed yet
