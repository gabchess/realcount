"""Inject failures at requests recorded from successful production traversals."""

from collections import Counter
from copy import deepcopy
from dataclasses import dataclass
import json

import pytest

from realcount.x_api import LiveError
from test_live import Fixture, dispatch, recover, response


@dataclass(frozen=True)
class Request:
    method: str
    path: str
    grant: str
    occurrence: int


class RecordingTransport:
    def __init__(self, wire, tokens, target=None, fault=None, reset=None):
        self.wire = wire
        self.roles = {"Bearer " + token: role for role, token in tokens.items()}
        self.target, self.fault, self.reset = target, fault, reset
        self.counts = Counter()
        self.trace = []

    def __call__(self, method, path, headers, body):
        key = (method, path, self.roles[headers["Authorization"]])
        self.counts[key] += 1
        request = Request(*key, self.counts[key])
        self.trace.append(request)
        if request == self.target and isinstance(self.fault, int):
            return response({"detail": "private denial"}, self.fault, {"x-rate-limit-reset": str(self.reset)})
        result = self.wire(method, path, headers, body)
        if request == self.target:
            payload = json.loads(result.body)
            location, flag, value = self.fault
            markers = payload if location == "body" else payload.setdefault("meta", {})
            markers[flag] = value
            return response(payload)
        return result


def ingest_flow(case):
    return lambda: case.live().ingest(case.limits)


def execute_flow(case):
    case.live().ingest(case.limits)
    case.select("202", "203")
    return lambda: dispatch(case)


def cleanup_flow(case):
    execute_flow(case)
    case.wire.hook = lambda method, url, body: response({}, 403) if method == "DELETE" else None
    with pytest.raises(LiveError, match="403"):
        dispatch(case)
    case.wire.hook = lambda *args: None
    return lambda: recover(case)


def observe_flow(case):
    execute_flow(case)
    case.wire.hook = lambda method, url, body: response({}, 500) if method == "POST" else None
    with pytest.raises(LiveError, match="500"):
        dispatch(case)
    case.wire.hook = lambda *args: None
    return lambda: recover(case)


@pytest.fixture(scope="module", params=[ingest_flow, execute_flow, cleanup_flow, observe_flow],
                ids=lambda flow: flow.__name__)
def recorded_flow(request, tmp_path_factory):
    case = Fixture(tmp_path_factory.mktemp(request.param.__name__))
    case.wire.following = [{"id": "401"}, {"id": "402"}]
    case.wire.blocking = [{"id": "501"}, {"id": "502"}]
    run = request.param(case)
    wire, now = deepcopy(case.wire), case.now
    files = case.live().files
    # Restore only this fixture's files, at their original owner-bound paths.
    copies = {path: path.read_bytes() if path.exists() else None for path in (files.store, files.money)}

    def reset(target=None, fault=None):
        for path, contents in copies.items():
            if contents is None:
                path.unlink(missing_ok=True)
            else:
                path.write_bytes(contents)
        case.now = now
        case.delays.clear()
        case.wire = RecordingTransport(deepcopy(wire), case.tokens, target, fault, reset=now + 600)

    reset()
    run()
    population = tuple(case.wire.trace)
    assert population and len(set(population)) == len(population)
    return case, run, reset, population


MARKERS = [(location, flag, value) for location in ("body", "meta") for flag, value in
           (("partial", True), ("truncated", True), ("partial", 0), ("truncated", "false"))]


@pytest.mark.parametrize("fault", [403, 429, *MARKERS])
def test_every_recorded_request_stops_the_flow(recorded_flow, fault, subtests):
    case, run, reset, population = recorded_flow
    for index, request in enumerate(population):
        with subtests.test(request=request, fault=fault):
            reset(request, fault)
            with pytest.raises(LiveError, match=str(fault) if isinstance(fault, int) else "ambiguous"):
                run()
            expected = list(population[:index + 1])
            assert case.wire.trace == expected
            status = case.live().status()
            if isinstance(fault, int):
                assert str(fault) in status["halt"] and "private denial" not in str(status)
                assert status["resume_after"] == case.wire.reset
                with pytest.raises(LiveError):
                    case.live().ingest(case.limits, resume=True)
                assert case.wire.trace == expected
            elif request.method in ("POST", "DELETE"):
                assert status["outcomes"]["cleanup_required"] == 1
                assert status["cleanup_held_usd"] != "0.000000"
