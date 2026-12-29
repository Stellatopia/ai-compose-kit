import pytest

from ai_compose_kit.errors import DefinitionError
from ai_compose_kit.expert_opportunities import count_host_reported_needs

EXPERT = "Alex"


def record(topic, need_ref, host=EXPERT, submitter=None, eligible=True):
    return {
        "topic": topic,
        "need_ref": need_ref,
        "host": host,
        "submitter": host if submitter is None else submitter,
        "eligible": eligible,
    }


def topic_records(topic, refs, host=EXPERT):
    return [record(topic, ref, host=host) for ref in refs]


TEN = [f"Q{i:02d}" for i in range(1, 11)]


def test_distinct_needs_across_apps_reordered_and_extended():
    steward = topic_records("T", TEN[:6])
    stellatopia = topic_records("T", TEN[6:])
    expected = [{"topic": "T", "distinct_count": 10, "single_host": True}]

    result = count_host_reported_needs(steward + stellatopia)
    assert result == expected
    assert count_host_reported_needs(stellatopia + steward) == expected
    assert count_host_reported_needs(list(reversed(steward + stellatopia))) == expected

    extended = count_host_reported_needs(steward + stellatopia + [record("T", "Q11")])
    assert extended == [{"topic": "T", "distinct_count": 11, "single_host": True}]
    assert set(extended[0]) == {"topic", "distinct_count", "single_host"}
    assert "Alex" not in repr(extended)
    assert "Q01" not in repr(extended)


def test_unknown_source_field_is_rejected_without_echoing_content():
    sentinel = "private-original-prompt-sentinel"
    records = topic_records("T", TEN)
    records[0]["original_prompt"] = sentinel
    with pytest.raises(DefinitionError) as caught:
        count_host_reported_needs(records)
    assert caught.value.code == "INVALID_INPUT"
    assert sentinel not in str(caught.value)


def test_single_need_retry_and_empty_scope():
    single = record("T", "Q01")
    expected = [{"topic": "T", "distinct_count": 1, "single_host": True}]
    assert count_host_reported_needs([single]) == expected
    assert count_host_reported_needs([single, single]) == expected
    assert count_host_reported_needs([]) == []
    assert count_host_reported_needs([{**single, "eligible": False}]) == []
    assert count_host_reported_needs([{**single, "submitter": "B"}]) == []


def test_retry_absent_ineligible_and_non_host_keep_count_at_nine():
    expected = [{"topic": "T", "distinct_count": 9, "single_host": True}]
    nine = topic_records("T", TEN[:9])
    assert count_host_reported_needs(nine) == expected

    retried = nine + [record("T", "Q09")]
    assert count_host_reported_needs(retried) == expected

    records = topic_records("T", TEN[:9])
    records.append(record("T", "Q10", eligible=False))
    assert count_host_reported_needs(records) == expected

    non_host = nine + [record("T", "Q10", host=EXPERT, submitter="B")]
    assert count_host_reported_needs(non_host) == expected


def test_second_host_split_topic_conflict_and_no_partial_success():
    ten = topic_records("T", TEN)
    second_host = ten[:9] + [record("T", "Q10", host="Riley")]
    assert count_host_reported_needs(second_host) == [
        {"topic": "T", "distinct_count": 10, "single_host": False},
    ]

    split = topic_records("T", TEN[:9]) + [record("U", "Q10")]
    expected = [
        {"topic": "T", "distinct_count": 9, "single_host": True},
        {"topic": "U", "distinct_count": 1, "single_host": True},
    ]
    assert count_host_reported_needs(split) == expected
    assert count_host_reported_needs(split[::-1]) == expected

    valid_u = topic_records("U", TEN)
    conflict = topic_records("T", TEN[:9]) + [
        record("T", "Q09", host="Riley"),
    ]
    for records in (valid_u + conflict, conflict + valid_u, conflict + conflict[:1]):
        with pytest.raises(DefinitionError) as caught:
            count_host_reported_needs(records)
        assert caught.value.code == "INVALID_INPUT"
        message = str(caught.value)
        for raw in ("T", "Q09", "Riley", EXPERT):
            assert raw not in message


def test_combined_rejections_return_both_topics_and_hide_raw_data():
    records = topic_records("excluded-topic-T", TEN[:9])
    records.append(record("excluded-topic-T", "Q09"))  # host retry
    records.extend(
        [
            record("excluded-topic-T", "Q10", host=EXPERT, submitter="B"),
            record("excluded-topic-T", "Q11", host=EXPERT, submitter="C"),
            record("excluded-topic-T", "Q12", host=EXPERT, submitter="D"),
            # A non-host claim with another asserted host is rejected before conflict checks.
            record("excluded-topic-T", "Q09", host="Riley", submitter="B"),
        ]
    )
    records.extend(topic_records("U", TEN))

    sentinel = "rejected-only-topic"
    records.append(record(sentinel, "Q01", submitter="B"))
    result = count_host_reported_needs(records)
    assert result == [
        {"topic": "U", "distinct_count": 10, "single_host": True},
        {"topic": "excluded-topic-T", "distinct_count": 9, "single_host": True},
    ]
    assert count_host_reported_needs(records[::-1]) == result
    rendered = repr(result)
    for hidden in (EXPERT, "Riley", "B", "C", "D", "Q09", "Q10", "Q11", "Q12", sentinel):
        assert hidden not in rendered


@pytest.mark.parametrize(
    "records",
    [
        None,
        "not-a-sequence",
        {},
        [None],
        [{"topic": "T", "need_ref": "Q01", "host": "Alex", "submitter": "Alex"}],
        [record("T", "Q01", eligible="yes")],
        [record("T", "Q01", eligible=1)],
        [record("T", "Q01", eligible=None)],
        [
            {
                "topic": "T",
                "need_ref": "Q01",
                "host": "Alex",
                "submitter": "Alex",
                "eligible": True,
                "x": 1,
            }
        ],
        [record("T", "Q01", host="")],
        [record("T", "Q01", submitter="   ")],
        [record("T", "Q01", host="Al\x00ex")],
        [record("", "Q01")],
        [record("T", "\ud800")],
    ],
)
def test_missing_trusted_scope_or_malformed_input_is_rejected(records):
    with pytest.raises(DefinitionError) as caught:
        count_host_reported_needs(records)
    assert caught.value.code == "INVALID_INPUT"


def test_ten_eligible_records_without_scope_field_do_not_return_all():
    records = topic_records("T", TEN)
    for item in records:
        del item["eligible"]
    with pytest.raises(DefinitionError) as caught:
        count_host_reported_needs(records)
    assert caught.value.code == "INVALID_INPUT"
