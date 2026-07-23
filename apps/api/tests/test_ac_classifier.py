"""AC classification / testability routing (atlas #337).

Deterministic heuristics over AC text + category; the LLM tie-break is injected so these run
offline. Core guarantee: vague/untestable ACs route to `manual` (never a fake test), and clear
API/UI/perf/security signals route to their strategy.
"""

from app.services.ac_classifier import classify_ac, VerifyStrategy as VS


def s(text, category=None, llm=None):
    return classify_ac(text, category, llm).strategy


def test_api_criterion_routes_to_api_tests():
    assert s("When POST /webhooks with a valid url, then it returns 201 with the id") == VS.api_tests
    assert s("GET /orders returns a JSON list with status code 200") == VS.api_tests


def test_authz_on_api_is_api_tests_not_security_scan():
    assert s("Only an admin can DELETE /users/{id}; others get 403") == VS.api_tests
    # authz phrased on the security category, still an API check
    assert s("Unauthorized requests to the API return 401", category="security") == VS.api_tests


def test_abstract_security_routes_to_scanner():
    assert s("Passwords are hashed and secrets are encrypted at rest", category="security") == VS.security_scan
    assert s("The app is not vulnerable to SQL injection", category="security") == VS.security_scan


def test_ui_behavior_routes_to_ui_judge():
    assert s("When I click Save, a success toast is displayed on the page") == VS.ui_judge
    assert s("The settings form renders with the current values", category="ux") == VS.ui_judge


def test_performance_routes_to_load_test():
    assert s("The endpoint responds within 200ms under 100 concurrent requests") == VS.load_test
    assert s("Handles 1000 rps", category="performance") == VS.load_test


def test_vague_ac_is_manual_never_faked():
    assert s("The dashboard should be intuitive and easy to use", category="ux") == VS.manual
    assert s("The app feels fast enough and looks clean") == VS.manual


def test_ambiguous_without_llm_is_manual():
    # no API/UI/perf/security signal → honest manual, not a guess
    c = classify_ac("The system behaves correctly for all customers")
    assert c.strategy == VS.manual and not c.auto_verifiable and "ambiguous" in c.reason


def test_ambiguous_uses_llm_tiebreak_when_provided():
    c = classify_ac("The system behaves correctly for all customers",
                    llm=lambda text, cat: "api_tests")
    assert c.strategy == VS.api_tests and c.auto_verifiable


def test_empty_is_manual():
    assert classify_ac("").strategy == VS.manual


def test_auto_verifiable_flag():
    assert classify_ac("GET /health returns 200").auto_verifiable is True
    assert classify_ac("looks nice").auto_verifiable is False
