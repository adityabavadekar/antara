from antara.serving import insights

ROWS = [
    {
        "sensor": "goes19",
        "gap_min": 20,
        "ssim": 0.95,
        "blend_ssim": 0.91,
        "l1_k": 1.1,
        "blend_l1_k": 1.4,
    },
    {
        "sensor": "goes19",
        "gap_min": 60,
        "ssim": 0.85,
        "blend_ssim": 0.78,
        "l1_k": 2.3,
        "blend_l1_k": 3.0,
    },
    {
        "sensor": "insat3ds",
        "gap_min": 60,
        "ssim": 0.87,
        "blend_ssim": 0.88,
        "l1_k": 2.0,
        "blend_l1_k": 2.5,
    },
]


def test_model_findings_are_computed_from_the_rows() -> None:
    by_id = {f["id"]: f for f in insights.model_findings(ROWS)}
    assert "2 of 3" in by_id["beats-blend"]["text"] and by_id["beats-blend"]["tone"] == "warn"
    assert by_id["largest-gain"]["evidence"] == {"sensor": "goes19", "gap_min": 60}
    assert by_id["hardest-case"]["evidence"]["gap_min"] == 60
    assert by_id["degradation-goes19"]["evidence"]["k_per_20_min"] == 0.6
    assert "single-gap-insat3ds" in by_id


def test_no_metrics_no_claims() -> None:
    assert insights.model_findings([]) == []
    assert insights.corpus_findings([]) == []


def test_corpus_findings_flag_incomplete_sensor() -> None:
    sensors = [
        {
            "sensor": "goes19",
            "available": True,
            "frames": 350,
            "span_hours": 58,
            "completeness": 1.0,
            "cloud_fraction_240k": 0.07,
            "gaps": [],
        },
        {
            "sensor": "insat3ds",
            "available": True,
            "frames": 319,
            "span_hours": 175,
            "completeness": 0.91,
            "missing_frames": 31,
            "cloud_fraction_240k": 0.2,
            "gaps": [{"minutes": 150}],
        },
    ]
    by_id = {f["id"]: f for f in insights.corpus_findings(sensors)}
    assert "669 frames" in by_id["corpus-size"]["text"]
    assert "2.5 h" in by_id["completeness"]["text"]
    assert by_id["cloudiness"]["text"].startswith("INSAT-3DS")
