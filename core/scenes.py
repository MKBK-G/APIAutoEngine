"""Consume caller-owned in-memory response objects. No request or credential keywords."""
import logging

from core.context import TestContext
from core.yaml_runner import run_case
from keywords.assertions import AssertKeywords
from keywords.variables import VariableKeywords

from core.cases import MODULES, load_checked
from keywords.model_scenes import ModelAssertions, SOURCES, VISIBLE
from core.scope_supplement import Blocked
from keywords import ops_scenes
from keywords import link_scenes


class _ReadAssertions(AssertKeywords, VariableKeywords):
    def __init__(self):
        self.ctx = TestContext({})


def evaluate(path, responses, *, aligned=False, report=None):
    """Caller must verify scope, same batch and sample alignment before opting in.

    Return only the result of the read-only fragment, never the complete scenario.
    No serialized / cached responses or implicit login. Use an isolated test process.
    """
    ops = path.stem in ops_scenes.SOURCES
    links = path.stem in link_scenes.SOURCES
    phased = ops or links
    model = path.stem in SOURCES or phased
    if report is None:
        report = {}
    if model:
        report.clear()
    if not aligned or path.parent.name not in MODULES[3:] or not __debug__:
        return "blocked"
    if model:
        if aligned is not True:
            return "blocked"
        try:
            spec = load_checked(path)
        except Exception:
            report["reason"] = "invalid_plan"
            return "blocked"
    else:
        spec = load_checked(path)
    spans = spec["contract"]["复用区间"]
    if (not phased and any(responses.get(span["来源"]) is None for span in spans)) or (
            phased and responses.get(spans[0]["来源"]) is None):
        if model:
            report["reason"] = "missing_source"
        return "blocked"
    previous = logging.root.manager.disable
    logging.disable(logging.CRITICAL)
    kw = None
    try:
        library = ops_scenes.OpsAssertions if ops else ModelAssertions
        if links:
            library = link_scenes.LinkAssertions
        kw = library(path.stem, responses, report) if model else _ReadAssertions()
        for span in spans:
            if model:
                if phased:
                    report["step"] = span["起"]
                kw.bind(span["来源"])
            else:
                kw.ctx.last_response = responses[span["来源"]]
            steps = spec["case"]["steps"][span["起"] - 1:span["止"]]
            for number, step in enumerate(steps, span["起"]):
                if model:
                    report["step"] = number
                if path.stem == VISIBLE and "extract" in step:
                    kw.extract_personal(step, run_case)
                    continue
                run_case(kw, {"steps": [step]})
                if "extract" in step:
                    value = kw.ctx.get_var(step["extract"]["name"])
                    if value is None or value == "":
                        return "blocked"
        return "fragment-pass"
    except Blocked as exc:
        if model:
            report["reason"] = str(exc)
        return "blocked"
    except AssertionError as exc:
        if links and report.get("functional") != "pass":
            report["functional"] = "fail"
        if model:
            report["reason"] = getattr(exc, "reason", "yaml_assertion")
        return "fragment-fail"
    except Exception:
        if phased:
            report["reason"] = "invalid_evidence"
        return "blocked"
    finally:
        if kw is not None:
            kw.ctx.last_response = None
            kw.ctx.variables.clear()
        logging.disable(previous)
