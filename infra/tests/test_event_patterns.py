"""Every EventBridge rule pattern stays simple enough for the service to accept.

Only EventBridge itself checks pattern complexity, so a bad pattern passes synth and
fails on deploy (the ingestion stack did, with "Rule is too complex"). The docs give
no number for the limit, only advice to use fewer wildcards and fewer repeated
sequences after one:
https://docs.aws.amazon.com/eventbridge/latest/userguide/eb-create-pattern-operators.html#eb-filtering-wildcard-matching-complexity
So this test allows plain values and the operators below, and at most one '*' in a
wildcard value. Anything else needs a reason from the docs before it goes in.
"""
import json

import pytest

ALLOWED_OPERATORS = {"prefix", "suffix", "anything-but", "exists", "equals-ignore-case", "wildcard"}


def _leaves(node, path=""):
    if isinstance(node, dict):
        for key, value in node.items():
            yield from _leaves(value, f"{path}.{key}")
    elif isinstance(node, list):
        for item in node:
            yield path, item


def _rules(templates):
    for stack, template in templates.items():
        for logical_id, rule in template.find_resources("AWS::Events::Rule").items():
            pattern = rule["Properties"].get("EventPattern")
            if pattern is not None:
                yield f"{stack}/{logical_id}", pattern


def _wildcards(matcher):
    if not isinstance(matcher, dict):
        return []
    found = []
    for op, value in matcher.items():
        if op == "wildcard":
            found += value if isinstance(value, list) else [value]
        elif isinstance(value, dict):
            found += _wildcards(value)
    return found


def _is_token(node):
    return len(node) == 1 and next(iter(node)) in ("Ref", "Fn::GetAtt", "Fn::ImportValue", "Fn::Join", "Fn::Sub")


def test_there_are_rules_to_check(templates):
    names = [name for name, _ in _rules(templates)]
    assert any(n.startswith("ingestion/") for n in names) and any(n.startswith("voice/") for n in names)


def test_patterns_use_only_simple_matchers(templates):
    for name, pattern in _rules(templates):
        for path, matcher in _leaves(pattern):
            if isinstance(matcher, dict) and _is_token(matcher):
                continue  # a bucket name or ARN that CloudFormation fills in
            if isinstance(matcher, dict):
                assert set(matcher) <= ALLOWED_OPERATORS, f"{name}{path}: {json.dumps(matcher)}"
                for wildcard in _wildcards(matcher):
                    assert isinstance(wildcard, str) and wildcard.count("*") <= 1, f"{name}{path}: {wildcard}"
            else:
                assert not (isinstance(matcher, str) and "*" in matcher), f"{name}{path}: {matcher}"


@pytest.mark.parametrize("pattern", ["*/resume/v*/*", "*/jd/*/*", "*/audio/*/*/*"])
def test_the_rejected_patterns_would_fail_this_check(pattern):
    assert pattern.count("*") > 1
