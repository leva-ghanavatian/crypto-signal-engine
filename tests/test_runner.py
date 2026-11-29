from signal_engine.ingestion.service import IngestionReport
from signal_engine.pipeline.compute import ComputeReport
from signal_engine.pipeline.evaluate import EvaluateReport
from signal_engine.pipeline.runner import PipelineRunner


class Stage:
    def __init__(self, name, calls, report, boom=False):
        self.name, self.calls, self.report, self.boom = name, calls, report, boom

    def _run(self, *args):
        self.calls.append((self.name, args))
        if self.boom:
            raise RuntimeError(f"{self.name} exploded")
        return self.report

    def ingest_all(self, timeframe=None): return self._run(timeframe)
    def compute_all(self, exchange, timeframe=None): return self._run(exchange, timeframe)
    def evaluate_all(self, exchange, timeframe=None): return self._run(exchange, timeframe)


def make(calls, boom=None, failed_symbols=()):
    return PipelineRunner(
        Stage("ingest", calls, IngestionReport(ok=3, failed=list(failed_symbols)), boom == "ingest"),
        Stage("compute", calls, ComputeReport(ok=3), boom == "compute"),
        Stage("evaluate", calls, EvaluateReport(ok=3), boom == "evaluate"),
        exchange="nobitex")


def test_stages_run_in_order_with_the_same_arguments():
    calls = []
    report = make(calls).run(timeframe=60)
    assert [c[0] for c in calls] == ["ingest", "compute", "evaluate"]
    assert calls[1][1] == ("nobitex", 60) and calls[2][1] == ("nobitex", 60)
    assert report.ok and not report.errors and report.seconds >= 0


def test_a_crashed_stage_is_recorded_and_later_stages_still_run():
    calls = []
    report = make(calls, boom="ingest").run()
    assert [c[0] for c in calls] == ["ingest", "compute", "evaluate"]     # exchange down: still analyse stored data
    assert not report.ok
    assert list(report.errors) == ["ingest"] and "exploded" in report.errors["ingest"]
    assert report.compute is not None and report.evaluate is not None


def test_failed_symbols_make_the_run_not_ok_without_being_errors():
    report = make([], failed_symbols=["BADIRT"]).run()
    assert not report.ok and not report.errors