from types import SimpleNamespace

from backend.services.prism_service import PrismService, UpdateClassification, classify_fallback


class FakeDecisions:
    def __init__(self, choice="explicit_commitment", fail=False):
        self.choice, self.fail, self.calls = choice, fail, []
    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.fail: raise RuntimeError("synthetic Prism outage")
        return SimpleNamespace(answers={"family_update_type": SimpleNamespace(choice=self.choice, probabilities={
            "explicit_commitment": 0.82, "follow_up_opportunity": 0.06, "family_event": 0.05,
            "potential_completion": 0.04, "ordinary_update": 0.03,
        })})


class FakeClient:
    def __init__(self, decisions): self.decisions = decisions


def test_prism_uses_documented_decisions_sdk_contract_and_is_marked_as_prism():
    decisions = FakeDecisions()
    result = PrismService(client=FakeClient(decisions), enabled=True).classify("I promised to call Mani")
    assert result.classification == UpdateClassification.EXPLICIT_COMMITMENT
    assert result.source == "sarvam_prism"
    assert decisions.calls[0]["model"] == "sarvam-prism"
    assert set(decisions.calls[0]) == {"model", "state", "questions"}


def test_prism_disabled_and_failure_are_distinguishable_validated_fallbacks():
    disabled = PrismService(client=FakeClient(FakeDecisions()), enabled=False).classify("I promised to call Mani")
    failed = PrismService(client=FakeClient(FakeDecisions(fail=True)), enabled=True).classify("I promised to call Mani")
    assert disabled.source == failed.source == "validated_fallback"
    assert disabled.classification == failed.classification == UpdateClassification.EXPLICIT_COMMITMENT


def test_fallback_distinguishes_follow_up_event_completion_and_ordinary_update():
    assert classify_fallback("Remind me to ask Papa how his appointment went").classification == UpdateClassification.FOLLOW_UP_OPPORTUNITY
    assert classify_fallback("Papa has an interview tomorrow").classification == UpdateClassification.FAMILY_EVENT
    assert classify_fallback("I already spoke to Ath").classification == UpdateClassification.POTENTIAL_COMPLETION
    assert classify_fallback("We planted marigolds today").classification == UpdateClassification.ORDINARY_UPDATE
