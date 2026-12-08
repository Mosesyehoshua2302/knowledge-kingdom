import lint_user_scope as lint


def test_repo_passes_the_scope_lint():
    assert lint.check() == []


def test_the_lint_looks_at_the_files_that_matter():
    names = {p.relative_to(lint.ROOT).as_posix() for p in lint.files()}
    assert {"agents/shared/state.py", "agents/shared/retrieval.py", "services/ingestion/store.py", "services/voice/store.py"} <= names


def test_function_without_user_id_fails(tmp_path):
    module = tmp_path / "store.py"
    module.write_text("def f(session_id):\n    return session_id\n")
    problems = lint.check_file(module)
    assert len(problems) == 1 and "f:" in problems[0]


def test_user_id_in_second_place_fails(tmp_path):
    module = tmp_path / "store.py"
    module.write_text("def f(session_id, user_id):\n    return 1\n")
    assert lint.check_file(module)


def test_function_with_no_parameters_fails(tmp_path):
    module = tmp_path / "store.py"
    module.write_text("def f():\n    return 1\n")
    assert lint.check_file(module)


def test_user_id_first_and_private_helpers_pass(tmp_path):
    module = tmp_path / "store.py"
    module.write_text("def f(user_id, session_id):\n    return 1\n\ndef _helper(x):\n    return x\n")
    assert lint.check_file(module) == []


def test_allowlisted_name_passes_but_only_by_name(tmp_path):
    module = tmp_path / "store.py"
    module.write_text("def now():\n    return 1\n\ndef other():\n    return 1\n")
    problems = lint.check_file(module)
    assert len(problems) == 1 and "other" in problems[0]


def test_every_allowlist_entry_has_a_reason():
    assert lint.ALLOWED and all(isinstance(r, str) and len(r) > 10 for r in lint.ALLOWED.values())


def test_a_new_store_module_is_picked_up(tmp_path):
    (tmp_path / "agents/shared").mkdir(parents=True)
    (tmp_path / "services/newsvc").mkdir(parents=True)
    (tmp_path / "services/newsvc/store.py").write_text("def read_all(session_id):\n    return []\n")
    (tmp_path / "services/newsvc/data_access.py").write_text("def read_all(session_id):\n    return []\n")
    assert len(lint.check(tmp_path)) == 2
