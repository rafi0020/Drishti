"""tests/test_system.py — run with: CVAE_AUTO_APPROVE=1 python -m pytest -q
(or plain python tests/test_system.py)."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["CVAE_AUTO_APPROVE"] = "1"

import config       # noqa: E402
import router       # noqa: E402


def test_data_residency_wall():
    """Sensitive content must route to the fallback model (cheaper/safer),
    never to the full reasoning model."""
    # The resolver downgrades reasoning->fallback when sensitive.
    route = router._resolve("reasoning", sensitive=True)
    fallback = config.LOCAL_FALLBACK_FOR_SENSITIVE
    assert route["model"] == fallback["model"], \
        f"Expected fallback model {fallback['model']}, got {route}"


def test_full_run_generates_project(tmp_path=None):
    import main
    import config
    config.AUTO_APPROVE = True
    from state import _slug
    result = main.run("Detect ATM vandalism across 344 cameras on 2x RTX 5000 Ada")
    files = set(result["generated_files"])
    assert "train.py" in files and "infer.py" in files
    assert "data.yaml" in files
    assert "k8s/deployment.yaml" in files
    # DatasetCurator
    assert "annotation_guide.md" in files, f"Missing annotation_guide.md; got: {files}"
    # Optimizer
    assert "optimize.sh" in files, f"Missing optimize.sh; got: {files}"
    # TestGen
    assert "tests/test_tracker.py" in files, f"Missing tests/test_tracker.py; got: {files}"
    # DocGen
    assert "docs/architecture.md" in files, f"Missing docs/architecture.md; got: {files}"
    assert result["artifacts"]["review_report"]["verdict"] == "pass"
    ws = result["workspace"]
    assert os.path.exists(os.path.join(ws, "infer.py"))
    print("OK:", len(files), "files (incl. 10 new specialist files) in", ws,
          "slug", _slug("x"))


if __name__ == "__main__":
    test_data_residency_wall()
    test_full_run_generates_project()
    print("\nALL TESTS PASSED")
